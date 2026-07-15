from __future__ import annotations

import argparse
import json
import re
import sqlite3
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from auto_pipeline import initialize_pipeline_database
from validation_engine import load_json


TOKEN_PATTERN = re.compile(r"[가-힣A-Za-z0-9]+")
STOPWORDS = {
    "그리고",
    "하지만",
    "정말",
    "제품",
    "운동",
    "사용",
    "후기",
    "추천",
    "이번",
    "있는",
    "없는",
    "with",
    "for",
    "the",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def initialize_performance_database(connection: sqlite3.Connection) -> None:
    initialize_pipeline_database(connection)
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS published_post_performance (
            snapshot_id TEXT NOT NULL,
            post_id TEXT NOT NULL,
            pipeline_run_id TEXT,
            campaign_id TEXT,
            title TEXT NOT NULL,
            post_url TEXT,
            views INTEGER NOT NULL,
            likes INTEGER NOT NULL,
            comments INTEGER NOT NULL,
            published_at TEXT,
            collected_at TEXT NOT NULL,
            performance_score REAL NOT NULL,
            raw_json TEXT NOT NULL,
            PRIMARY KEY (snapshot_id, post_id)
        );

        CREATE TABLE IF NOT EXISTS performance_reports (
            report_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            total_posts INTEGER NOT NULL,
            report_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS performance_training_data (
            report_id TEXT NOT NULL,
            post_id TEXT NOT NULL,
            label TEXT NOT NULL,
            training_json TEXT NOT NULL,
            PRIMARY KEY (report_id, post_id)
        );
        """
    )


def extract_records(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("posts", "data", "items", "results", "performance"):
            value = data.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    raise ValueError("Performance JSON must contain a list of post metric records.")


def first_value(record: dict[str, Any], keys: tuple[str, ...], default: Any = "") -> Any:
    for key in keys:
        value = record.get(key)
        if value is not None:
            return value
    return default


def to_int(value: Any) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, str):
        value = value.replace(",", "").strip()
    return int(pd.to_numeric(value, errors="coerce") or 0)


def normalize_records(data: Any, collected_at: str | None = None) -> list[dict[str, Any]]:
    collected_at = collected_at or utc_now()
    normalized = []
    for index, record in enumerate(extract_records(data), start=1):
        views = to_int(first_value(record, ("views", "view_count", "hits", "조회수"), 0))
        likes = to_int(first_value(record, ("likes", "like_count", "sympathy", "공감"), 0))
        comments = to_int(first_value(record, ("comments", "comment_count", "댓글"), 0))
        post_id = str(first_value(record, ("post_id", "id", "logNo", "url"), index))
        title = str(first_value(record, ("title", "subject", "name"), ""))
        performance_score = float(views + likes * 5 + comments * 15)
        normalized.append(
            {
                "post_id": post_id,
                "pipeline_run_id": str(first_value(record, ("pipeline_run_id", "run_id"), "")),
                "campaign_id": str(first_value(record, ("campaign_id",), "")),
                "title": title,
                "post_url": str(first_value(record, ("post_url", "url", "link"), "")),
                "views": views,
                "likes": likes,
                "comments": comments,
                "published_at": str(first_value(record, ("published_at", "published_date", "date"), "")),
                "collected_at": collected_at,
                "performance_score": performance_score,
                "raw": record,
            }
        )
    return normalized


def load_generated_context(connection: sqlite3.Connection, pipeline_run_id: str) -> dict[str, Any]:
    if not pipeline_run_id:
        return {}
    row = connection.execute(
        """
        SELECT product_json, generated_post_json, validation_json
        FROM generated_posts
        WHERE pipeline_run_id = ?
        """,
        (pipeline_run_id,),
    ).fetchone()
    if not row:
        return {}
    generated = json.loads(row[1])
    return {
        "product": json.loads(row[0]),
        "generated_post": generated,
        "validation": json.loads(row[2]),
        "article_type": generated.get("article_type", ""),
        "content_length": len(str(generated.get("content", ""))),
        "hashtags": generated.get("hashtags", []),
        "scores": generated.get("scores", {}),
    }


def save_performance_snapshot(
    db_path: str | Path,
    records: list[dict[str, Any]],
    snapshot_id: str,
) -> None:
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_performance_database(connection)
            connection.executemany(
                """
                INSERT OR REPLACE INTO published_post_performance (
                    snapshot_id, post_id, pipeline_run_id, campaign_id, title,
                    post_url, views, likes, comments, published_at, collected_at,
                    performance_score, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        snapshot_id,
                        record["post_id"],
                        record["pipeline_run_id"],
                        record["campaign_id"],
                        record["title"],
                        record["post_url"],
                        record["views"],
                        record["likes"],
                        record["comments"],
                        record["published_at"],
                        record["collected_at"],
                        record["performance_score"],
                        json.dumps(record["raw"], ensure_ascii=False),
                    )
                    for record in records
                ],
            )


def tokenize(text: str) -> list[str]:
    return [
        token.lower()
        for token in TOKEN_PATTERN.findall(text)
        if len(token) >= 2 and token.lower() not in STOPWORDS
    ]


def enrich_records(db_path: str | Path, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_performance_database(connection)
        enriched = []
        for record in records:
            context = load_generated_context(connection, record.get("pipeline_run_id", ""))
            generated = context.get("generated_post", {})
            title = record["title"] or (generated.get("title_candidates") or [""])[0]
            enriched.append(
                {
                    **record,
                    "title": title,
                    "title_length": len(title),
                    "content_length": context.get("content_length", 0),
                    "article_type": context.get("article_type", ""),
                    "hashtags": context.get("hashtags", []),
                    "writer_scores": context.get("scores", {}),
                    "product": context.get("product", {}),
                }
            )
    return enriched


def summarize_group(records: list[dict[str, Any]]) -> dict[str, Any]:
    if not records:
        return {
            "count": 0,
            "average_views": 0,
            "average_likes": 0,
            "average_comments": 0,
            "average_title_length": 0,
            "average_content_length": 0,
            "common_words": [],
            "article_types": {},
        }
    frame = pd.DataFrame(records)
    words = Counter()
    article_types = Counter()
    hashtags = Counter()
    for record in records:
        words.update(tokenize(record.get("title", "")))
        article_type = record.get("article_type")
        if article_type:
            article_types[article_type] += 1
        hashtags.update(record.get("hashtags") or [])
    return {
        "count": len(records),
        "average_views": round(float(frame["views"].mean()), 1),
        "average_likes": round(float(frame["likes"].mean()), 1),
        "average_comments": round(float(frame["comments"].mean()), 1),
        "average_title_length": round(float(frame["title_length"].mean()), 1),
        "average_content_length": round(float(frame["content_length"].mean()), 1),
        "common_words": [word for word, _ in words.most_common(10)],
        "common_hashtags": [tag for tag, _ in hashtags.most_common(10)],
        "article_types": dict(article_types.most_common()),
    }


def compact_post(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "post_id": record["post_id"],
        "pipeline_run_id": record.get("pipeline_run_id", ""),
        "campaign_id": record.get("campaign_id", ""),
        "title": record["title"],
        "views": record["views"],
        "likes": record["likes"],
        "comments": record["comments"],
        "published_at": record["published_at"],
        "performance_score": record["performance_score"],
        "article_type": record.get("article_type", ""),
        "title_length": record.get("title_length", 0),
        "content_length": record.get("content_length", 0),
    }


def build_writer_feedback(top_summary: dict[str, Any], bottom_summary: dict[str, Any]) -> dict[str, Any]:
    target_title_length = top_summary.get("average_title_length") or 0
    target_content_length = top_summary.get("average_content_length") or 0
    recommended_types = list(top_summary.get("article_types", {}).keys())[:3]
    return {
        "title_generation_rules": {
            "target_length": round(target_title_length, 1),
            "include_keywords": top_summary.get("common_words", [])[:5],
            "avoid_overused_low_performance_words": bottom_summary.get("common_words", [])[:5],
        },
        "content_rules": {
            "target_length": round(target_content_length, 1),
            "recommended_article_types": recommended_types,
            "recommended_hashtags": top_summary.get("common_hashtags", [])[:5],
        },
        "seo_rules": {
            "reinforce_keywords": top_summary.get("common_words", [])[:8],
            "review_low_performance_patterns": bottom_summary.get("common_words", [])[:8],
        },
        "writer_notes": [
            "Use the top-performing title words as candidate SEO hooks.",
            "Reduce patterns repeatedly found in low-performing titles.",
            "Prefer article structures that appear in top-performing posts.",
            "Keep the draft practical enough to invite comments and saves.",
        ],
    }


def build_training_data(
    report_id: str,
    top_records: list[dict[str, Any]],
    bottom_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    for label, records in (("high_performance", top_records), ("low_performance", bottom_records)):
        for record in records:
            rows.append(
                {
                    "report_id": report_id,
                    "post_id": record["post_id"],
                    "label": label,
                    "input": {
                        "product": record.get("product", {}),
                        "title": record["title"],
                        "article_type": record.get("article_type", ""),
                        "title_length": record.get("title_length", 0),
                        "content_length": record.get("content_length", 0),
                        "hashtags": record.get("hashtags", []),
                    },
                    "output": {
                        "views": record["views"],
                        "likes": record["likes"],
                        "comments": record["comments"],
                        "performance_score": record["performance_score"],
                        "label": label,
                    },
                }
            )
    return rows


def build_report(
    records: list[dict[str, Any]],
    report_id: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    report_id = report_id or str(uuid.uuid4())
    created_at = created_at or utc_now()
    sorted_records = sorted(records, key=lambda item: item["performance_score"], reverse=True)
    top_posts = sorted_records[:5]
    bottom_posts = list(reversed(sorted_records[-5:])) if sorted_records else []
    top_summary = summarize_group(top_posts)
    bottom_summary = summarize_group(bottom_posts)
    training_data = build_training_data(report_id, top_posts, bottom_posts)
    return {
        "report_id": report_id,
        "created_at": created_at,
        "total_posts": len(records),
        "summary": {
            "total_views": sum(record["views"] for record in records),
            "total_likes": sum(record["likes"] for record in records),
            "total_comments": sum(record["comments"] for record in records),
            "average_performance_score": round(
                sum(record["performance_score"] for record in records) / len(records), 1
            )
            if records
            else 0,
        },
        "top_posts": [compact_post(record) for record in top_posts],
        "bottom_posts": [compact_post(record) for record in bottom_posts],
        "top_post_analysis": top_summary,
        "bottom_post_analysis": bottom_summary,
        "writer_engine_feedback": build_writer_feedback(top_summary, bottom_summary),
        "ai_retraining_data": training_data,
    }


def save_report(db_path: str | Path, report: dict[str, Any]) -> None:
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_performance_database(connection)
            connection.execute(
                "INSERT INTO performance_reports VALUES (?, ?, ?, ?)",
                (
                    report["report_id"],
                    report["created_at"],
                    report["total_posts"],
                    json.dumps(report, ensure_ascii=False),
                ),
            )
            connection.executemany(
                "INSERT OR REPLACE INTO performance_training_data VALUES (?, ?, ?, ?)",
                [
                    (
                        item["report_id"],
                        item["post_id"],
                        item["label"],
                        json.dumps(item, ensure_ascii=False),
                    )
                    for item in report["ai_retraining_data"]
                ],
            )


def run_performance_tracking(
    metrics_data: Any,
    db_path: str | Path,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    snapshot_id = str(uuid.uuid4())
    records = normalize_records(metrics_data)
    save_performance_snapshot(db_path, records, snapshot_id)
    enriched = enrich_records(db_path, records)
    report = build_report(enriched)
    save_report(db_path, report)
    if output_path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def load_latest_performance_report(db_path: str | Path) -> dict[str, Any] | None:
    if not Path(db_path).exists():
        return None
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_performance_database(connection)
        row = connection.execute(
            "SELECT report_json FROM performance_reports ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    return json.loads(row[0]) if row else None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Track published blog performance and build Writer feedback.")
    parser.add_argument("--metrics", required=True, help="Published post metrics JSON")
    parser.add_argument("--db", default="result/blog_analysis.db", help="SQLite database path")
    parser.add_argument("--output", default="result/performance_report.json", help="Report JSON path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = run_performance_tracking(
        load_json(args.metrics),
        db_path=args.db,
        output_path=args.output,
    )
    print(
        json.dumps(
            {
                "report_id": report["report_id"],
                "total_posts": report["total_posts"],
                "output": str(Path(args.output).resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

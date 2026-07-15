from __future__ import annotations

import argparse
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_pipeline import run_pipeline
from blog_connector import campaign_to_product, initialize_connector_database
from validation_engine import load_json


SCORE_KEYS = [
    "title_score",
    "seo_score",
    "natural_score",
    "experience_score",
    "trust_score",
    "engagement_score",
]


def initialize_batch_database(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS campaign_test_runs (
            batch_run_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            requested_count INTEGER NOT NULL,
            tested_count INTEGER NOT NULL,
            report_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS campaign_test_results (
            batch_run_id TEXT NOT NULL,
            campaign_id TEXT NOT NULL,
            campaign_name TEXT NOT NULL,
            pipeline_run_id TEXT NOT NULL,
            title_score INTEGER NOT NULL,
            seo_score INTEGER NOT NULL,
            natural_score INTEGER NOT NULL,
            experience_score INTEGER NOT NULL,
            trust_score INTEGER NOT NULL,
            engagement_score INTEGER NOT NULL,
            average_score REAL NOT NULL,
            issues_json TEXT NOT NULL,
            generated_post_path TEXT NOT NULL,
            PRIMARY KEY (batch_run_id, campaign_id),
            FOREIGN KEY (batch_run_id) REFERENCES campaign_test_runs(batch_run_id)
        );
        """
    )


def load_recent_campaigns(db_path: str | Path, limit: int = 10) -> list[dict[str, Any]]:
    db_path = Path(db_path)
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_connector_database(connection)
        rows = connection.execute(
            """
            SELECT campaign_json
            FROM collected_campaigns
            ORDER BY last_seen_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def validation_for_pipeline(db_path: str | Path, pipeline_run_id: str) -> dict[str, Any]:
    with closing(sqlite3.connect(db_path)) as connection:
        row = connection.execute(
            "SELECT validation_json FROM generated_posts WHERE pipeline_run_id = ?",
            (pipeline_run_id,),
        ).fetchone()
    if not row:
        raise ValueError(f"Validation result not found: {pipeline_run_id}")
    return json.loads(row[0])


def result_scores(validation: dict[str, Any]) -> dict[str, int]:
    return {
        "title_score": int(validation["details"]["title"]["score"]),
        "seo_score": int(validation["seo_score"]),
        "natural_score": int(validation["natural_score"]),
        "experience_score": int(validation["experience_score"]),
        "trust_score": int(validation["trust_score"]),
        "engagement_score": int(validation["engagement_score"]),
    }


def analyze_issues(issues: list[dict[str, Any]]) -> list[str]:
    return [
        f"[{issue.get('category', 'general')}] {issue.get('message', '')}"
        for issue in issues
    ]


def build_report(
    batch_run_id: str,
    created_at: str,
    requested_count: int,
    results: list[dict[str, Any]],
) -> dict[str, Any]:
    sorted_results = sorted(results, key=lambda item: item["average_score"], reverse=True)
    return {
        "batch_run_id": batch_run_id,
        "created_at": created_at,
        "requested_count": requested_count,
        "tested_count": len(results),
        "low_score_posts": [
            result
            for result in results
            if any(result[key] < 80 for key in SCORE_KEYS)
        ],
        "recommended_top_5": sorted_results[:5],
        "bottom_5_analysis": [
            {
                "campaign_id": result["campaign_id"],
                "campaign_name": result["campaign_name"],
                "average_score": result["average_score"],
                "issues": result["issue_summary"],
            }
            for result in sorted(sorted_results[-5:], key=lambda item: item["average_score"])
        ],
        "results": results,
    }


def save_report(db_path: str | Path, report: dict[str, Any]) -> None:
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_batch_database(connection)
            connection.execute(
                "INSERT INTO campaign_test_runs VALUES (?, ?, ?, ?, ?)",
                (
                    report["batch_run_id"],
                    report["created_at"],
                    report["requested_count"],
                    report["tested_count"],
                    json.dumps(report, ensure_ascii=False),
                ),
            )
            connection.executemany(
                """
                INSERT INTO campaign_test_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        report["batch_run_id"],
                        result["campaign_id"],
                        result["campaign_name"],
                        result["pipeline_run_id"],
                        result["title_score"],
                        result["seo_score"],
                        result["natural_score"],
                        result["experience_score"],
                        result["trust_score"],
                        result["engagement_score"],
                        result["average_score"],
                        json.dumps(result["issues"], ensure_ascii=False),
                        result["generated_post_path"],
                    )
                    for result in report["results"]
                ],
            )


def run_batch_test(
    db_path: str | Path,
    rules: dict[str, Any],
    output_dir: str | Path,
    limit: int = 10,
    report_path: str | Path | None = None,
) -> dict[str, Any]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    batch_run_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    campaigns = load_recent_campaigns(db_path, limit)
    results = []
    for campaign in campaigns:
        generated_path = output_dir / f"generated_post-{campaign['campaign_id']}.json"
        pipeline = run_pipeline(campaign_to_product(campaign), rules, db_path, generated_path)
        validation = validation_for_pipeline(db_path, pipeline["pipeline_run_id"])
        scores = result_scores(validation)
        issues = validation.get("issues", [])
        results.append(
            {
                "campaign_id": campaign["campaign_id"],
                "campaign_name": campaign["title"],
                "pipeline_run_id": pipeline["pipeline_run_id"],
                **scores,
                "average_score": round(sum(scores.values()) / len(scores), 1),
                "issues": issues,
                "issue_summary": analyze_issues(issues),
                "generated_post_path": str(generated_path.resolve()),
            }
        )
    report = build_report(batch_run_id, created_at, limit, results)
    save_report(db_path, report)
    report_path = Path(report_path or output_dir / "campaign_test_report.json")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def load_latest_report(db_path: str | Path) -> dict[str, Any] | None:
    if not Path(db_path).exists():
        return None
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_batch_database(connection)
        row = connection.execute(
            "SELECT report_json FROM campaign_test_runs ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    return json.loads(row[0]) if row else None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Batch-test recent collected campaigns.")
    parser.add_argument("--rules", required=True, help="Path to blog_rules.json")
    parser.add_argument("--db", default="result/blog_analysis.db", help="SQLite database path")
    parser.add_argument("--output-dir", default="result/batch_test", help="Generated posts directory")
    parser.add_argument("--output", default="result/batch_test/campaign_test_report.json")
    parser.add_argument("--limit", type=int, default=10, help="Recent campaign count")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = run_batch_test(
        args.db,
        load_json(args.rules),
        args.output_dir,
        limit=args.limit,
        report_path=args.output,
    )
    print(
        json.dumps(
            {
                "batch_run_id": report["batch_run_id"],
                "requested_count": report["requested_count"],
                "tested_count": report["tested_count"],
                "low_score_count": len(report["low_score_posts"]),
                "output": str(Path(args.output).resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

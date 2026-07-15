from __future__ import annotations

import argparse
import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from validation_engine import load_json
from validation_engine_v2 import validate_v2
from writer_engine_v3 import generate_v3, latest_article_type, save_article_type


def initialize_pipeline_database(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS generated_posts (
            pipeline_run_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            product_name TEXT NOT NULL,
            category TEXT NOT NULL,
            product_json TEXT NOT NULL,
            generated_post_json TEXT NOT NULL,
            validation_json TEXT NOT NULL,
            seo_score INTEGER NOT NULL,
            natural_score INTEGER NOT NULL,
            experience_score INTEGER NOT NULL,
            trust_score INTEGER NOT NULL,
            engagement_score INTEGER NOT NULL,
            approved INTEGER NOT NULL DEFAULT 0,
            approved_at TEXT
        )
        """
    )
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(generated_posts)").fetchall()
    }
    if "approved" not in columns:
        connection.execute("ALTER TABLE generated_posts ADD COLUMN approved INTEGER NOT NULL DEFAULT 0")
    if "approved_at" not in columns:
        connection.execute("ALTER TABLE generated_posts ADD COLUMN approved_at TEXT")


def pipeline_output(writer_result: dict[str, Any], validation: dict[str, Any]) -> dict[str, Any]:
    return {
        "article_type": writer_result["article_type"],
        "article_type_label": writer_result["article_type_label"],
        "title_candidates": writer_result["title_candidates"],
        "content": writer_result["content"],
        "hashtags": writer_result["hashtags"],
        "scores": {
            "seo_score": validation["seo_score"],
            "natural_score": validation["natural_score"],
            "experience_score": validation["experience_score"],
            "trust_score": validation["trust_score"],
            "engagement_score": validation["engagement_score"],
        },
    }


def save_pipeline_result(
    db_path: str | Path,
    pipeline_run_id: str,
    created_at: str,
    product: dict[str, Any],
    generated_post: dict[str, Any],
    validation: dict[str, Any],
) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    scores = generated_post["scores"]
    product_name = str(product.get("product_name") or product.get("name") or "")
    category = str(product.get("category") or "운동용품")
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_pipeline_database(connection)
            connection.execute(
                """
                INSERT INTO generated_posts (
                    pipeline_run_id, created_at, product_name, category, product_json,
                    generated_post_json, validation_json, seo_score, natural_score,
                    experience_score, trust_score, engagement_score
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pipeline_run_id,
                    created_at,
                    product_name,
                    category,
                    json.dumps(product, ensure_ascii=False),
                    json.dumps(generated_post, ensure_ascii=False),
                    json.dumps(validation, ensure_ascii=False),
                    scores["seo_score"],
                    scores["natural_score"],
                    scores["experience_score"],
                    scores["trust_score"],
                    scores["engagement_score"],
                ),
            )


def run_pipeline(
    product: dict[str, Any],
    rules: dict[str, Any],
    db_path: str | Path,
    output_path: str | Path | None = None,
) -> dict[str, Any]:
    if not str(product.get("product_name") or product.get("name") or "").strip():
        raise ValueError("Product JSON requires 'product_name' or 'name'.")
    pipeline_run_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    writer_result = generate_v3(rules, product, previous_type=latest_article_type(db_path))
    validation = validate_v2(
        writer_result,
        rules=rules,
        product=product,
        db_path=db_path,
    )
    generated_post = pipeline_output(writer_result, validation)
    save_pipeline_result(db_path, pipeline_run_id, created_at, product, generated_post, validation)
    save_article_type(db_path, writer_result["article_type"], str(product.get("product_name") or product.get("name")), pipeline_run_id)
    result = {
        "pipeline_run_id": pipeline_run_id,
        "created_at": created_at,
        **generated_post,
    }
    if output_path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def list_pipeline_runs(db_path: str | Path, limit: int = 20) -> list[dict[str, Any]]:
    db_path = Path(db_path)
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_pipeline_database(connection)
        rows = connection.execute(
            """
            SELECT pipeline_run_id, created_at, product_name, category, seo_score,
                   natural_score, experience_score, trust_score, engagement_score, approved
            FROM generated_posts
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    keys = [
        "pipeline_run_id",
        "created_at",
        "product_name",
        "category",
        "seo_score",
        "natural_score",
        "experience_score",
        "trust_score",
        "engagement_score",
        "approved",
    ]
    return [dict(zip(keys, row)) for row in rows]


def load_pipeline_run(db_path: str | Path, pipeline_run_id: str) -> dict[str, Any] | None:
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_pipeline_database(connection)
        row = connection.execute(
            """
            SELECT product_json, generated_post_json, validation_json, created_at, approved, approved_at
            FROM generated_posts
            WHERE pipeline_run_id = ?
            """,
            (pipeline_run_id,),
        ).fetchone()
    if not row:
        return None
    return {
        "pipeline_run_id": pipeline_run_id,
        "product": json.loads(row[0]),
        "generated_post": json.loads(row[1]),
        "validation": json.loads(row[2]),
        "created_at": row[3],
        "approved": bool(row[4]),
        "approved_at": row[5],
    }


def approve_pipeline_run(db_path: str | Path, pipeline_run_id: str) -> dict[str, Any]:
    approved_at = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_pipeline_database(connection)
            cursor = connection.execute(
                """
                UPDATE generated_posts
                SET approved = 1, approved_at = ?
                WHERE pipeline_run_id = ?
                """,
                (approved_at, pipeline_run_id),
            )
            if cursor.rowcount == 0:
                raise ValueError(f"Pipeline run not found: {pipeline_run_id}")
    return {"pipeline_run_id": pipeline_run_id, "approved": True, "approved_at": approved_at}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Writer Engine and V2 validation automatically.")
    parser.add_argument("--product", required=True, help="Path to product JSON")
    parser.add_argument("--rules", required=True, help="Path to blog_rules.json")
    parser.add_argument("--db", default="result/blog_analysis.db", help="SQLite output path")
    parser.add_argument("--output", default="generated_post.json", help="Generated post JSON path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_pipeline(
        load_json(args.product),
        load_json(args.rules),
        db_path=args.db,
        output_path=args.output,
    )
    print(
        json.dumps(
            {
                "pipeline_run_id": result["pipeline_run_id"],
                "output": str(Path(args.output).resolve()),
                "scores": result["scores"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_pipeline import initialize_pipeline_database
from blog_connector import initialize_connector_database
from image_analyzer import initialize_image_database
from naver_draft_uploader import initialize_draft_database
from performance_tracker import initialize_performance_database


def today_prefix() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def table_exists(connection: sqlite3.Connection, table: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def safe_count(connection: sqlite3.Connection, query: str, params: tuple[Any, ...] = ()) -> int:
    try:
        row = connection.execute(query, params).fetchone()
    except sqlite3.OperationalError:
        return 0
    return int(row[0] or 0) if row else 0


def safe_average(connection: sqlite3.Connection, column: str) -> float:
    try:
        row = connection.execute(f"SELECT AVG({column}) FROM generated_posts").fetchone()
    except sqlite3.OperationalError:
        return 0.0
    return round(float(row[0] or 0), 1)


def latest_json(
    connection: sqlite3.Connection,
    table: str,
    json_column: str,
    order_column: str,
) -> dict[str, Any] | None:
    if not table_exists(connection, table):
        return None
    row = connection.execute(
        f"SELECT {json_column} FROM {table} ORDER BY {order_column} DESC LIMIT 1"
    ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0])
    except (TypeError, json.JSONDecodeError):
        return None


def latest_image_analysis(connection: sqlite3.Connection) -> dict[str, Any] | None:
    if not table_exists(connection, "image_analyses"):
        return None
    row = connection.execute(
        """
        SELECT campaign_id, analysis_json, created_at
        FROM image_analyses
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    if not row:
        return None
    try:
        analysis = json.loads(row[1])
    except json.JSONDecodeError:
        analysis = {}
    return {"campaign_id": row[0], "created_at": row[2], **analysis}


def latest_writer_feedback(connection: sqlite3.Connection) -> dict[str, Any] | None:
    performance = latest_json(connection, "performance_reports", "report_json", "created_at")
    if performance and performance.get("writer_engine_feedback"):
        return {
            "source": "performance_report",
            "report_id": performance.get("report_id", ""),
            **performance["writer_engine_feedback"],
        }
    return None


def published_count(connection: sqlite3.Connection) -> int:
    if table_exists(connection, "published_post_performance"):
        return safe_count(connection, "SELECT COUNT(DISTINCT post_id) FROM published_post_performance")
    return 0


def collect_admin_status(db_path: str | Path) -> dict[str, Any]:
    db_path = Path(db_path)
    if not db_path.exists():
        return {
            "metrics": {
                "today_campaigns": 0,
                "generated_posts": 0,
                "pending_review": 0,
                "draft_saved": 0,
                "published_posts": 0,
                "average_seo": 0.0,
                "average_natural": 0.0,
            },
            "latest_performance_report": None,
            "latest_writer_feedback": None,
            "latest_image_analysis": None,
        }

    today = today_prefix()
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_connector_database(connection)
        initialize_pipeline_database(connection)
        initialize_draft_database(connection)
        initialize_performance_database(connection)
        initialize_image_database(connection)
        today_campaigns = safe_count(
            connection,
            """
            SELECT COUNT(*)
            FROM collected_campaigns
            WHERE substr(COALESCE(detected_at, last_seen_at), 1, 10) = ?
            """,
            (today,),
        )
        generated_posts = safe_count(connection, "SELECT COUNT(*) FROM generated_posts")
        pending_review = safe_count(
            connection,
            "SELECT COUNT(*) FROM generated_posts WHERE COALESCE(approved, 0) = 0",
        )
        draft_saved = safe_count(connection, "SELECT COUNT(*) FROM draft_posts")
        latest_performance = latest_json(connection, "performance_reports", "report_json", "created_at")
        status = {
            "metrics": {
                "today_campaigns": today_campaigns,
                "generated_posts": generated_posts,
                "pending_review": pending_review,
                "draft_saved": draft_saved,
                "published_posts": published_count(connection),
                "average_seo": safe_average(connection, "seo_score"),
                "average_natural": safe_average(connection, "natural_score"),
            },
            "latest_performance_report": latest_performance,
            "latest_writer_feedback": latest_writer_feedback(connection),
            "latest_image_analysis": latest_image_analysis(connection),
        }
    return status


def performance_summary(report: dict[str, Any] | None) -> dict[str, Any]:
    if not report:
        return {}
    summary = report.get("summary", {})
    top_posts = report.get("top_posts") or []
    bottom_posts = report.get("bottom_posts") or []
    return {
        "report_id": report.get("report_id", ""),
        "created_at": report.get("created_at", ""),
        "total_posts": report.get("total_posts", 0),
        "total_views": summary.get("total_views", 0),
        "average_performance_score": summary.get("average_performance_score", 0),
        "top_post": top_posts[0].get("title", "") if top_posts else "",
        "bottom_post": bottom_posts[0].get("title", "") if bottom_posts else "",
    }

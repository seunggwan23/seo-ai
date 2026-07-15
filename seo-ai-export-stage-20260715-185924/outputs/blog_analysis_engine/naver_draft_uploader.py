from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from auto_pipeline import initialize_pipeline_database


DEFAULT_NODE = Path(
    r"C:\Users\Main\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe"
)
DEFAULT_CONFIG = Path(__file__).resolve().parent / "sample_data" / "naver_uploader_config.json"


UploaderProvider = Callable[[dict[str, Any]], dict[str, Any]]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def initialize_draft_database(connection: sqlite3.Connection) -> None:
    initialize_pipeline_database(connection)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS draft_posts (
            id TEXT PRIMARY KEY,
            campaign_id TEXT,
            pipeline_run_id TEXT NOT NULL,
            title TEXT NOT NULL,
            draft_id TEXT NOT NULL,
            draft_url TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS draft_upload_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            pipeline_run_id TEXT,
            level TEXT NOT NULL,
            message TEXT NOT NULL,
            details_json TEXT
        )
        """
    )


def log_upload(
    connection: sqlite3.Connection,
    level: str,
    message: str,
    pipeline_run_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    initialize_draft_database(connection)
    connection.execute(
        """
        INSERT INTO draft_upload_logs (
            created_at, pipeline_run_id, level, message, details_json
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            utc_now(),
            pipeline_run_id,
            level,
            message,
            json.dumps(details or {}, ensure_ascii=False),
        ),
    )


def _safe_images(product: dict[str, Any]) -> list[str]:
    images = product.get("source_images") or product.get("images") or []
    safe: list[str] = []
    for image in images:
        path = Path(str(image))
        if path.exists() and path.is_file():
            safe.append(str(path.resolve()))
    return safe


def _campaign_id_for_run(connection: sqlite3.Connection, pipeline_run_id: str) -> str:
    try:
        row = connection.execute(
            """
            SELECT campaign_id
            FROM collected_campaigns
            WHERE pipeline_run_id = ?
            ORDER BY last_seen_at DESC
            LIMIT 1
            """,
            (pipeline_run_id,),
        ).fetchone()
    except sqlite3.OperationalError:
        return ""
    return str(row[0]) if row else ""


def load_approved_post(db_path: str | Path, pipeline_run_id: str | None = None) -> dict[str, Any]:
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_draft_database(connection)
        if pipeline_run_id:
            row = connection.execute(
                """
                SELECT pipeline_run_id, product_json, generated_post_json, approved
                FROM generated_posts
                WHERE pipeline_run_id = ?
                """,
                (pipeline_run_id,),
            ).fetchone()
        else:
            row = connection.execute(
                """
                SELECT pipeline_run_id, product_json, generated_post_json, approved
                FROM generated_posts
                WHERE approved = 1
                ORDER BY approved_at DESC, created_at DESC
                LIMIT 1
                """
            ).fetchone()
        if not row:
            raise ValueError("Approved generated post was not found.")
        if not bool(row[3]):
            raise ValueError("This generated post is not approved yet.")
        product = json.loads(row[1])
        generated_post = json.loads(row[2])
        title_candidates = generated_post.get("title_candidates") or []
        title = str(title_candidates[0] if title_candidates else product.get("product_name") or "")
        content = str(generated_post.get("content") or "")
        if not title.strip() or not content.strip():
            raise ValueError("Approved post must contain both title and content.")
        return {
            "pipeline_run_id": str(row[0]),
            "campaign_id": _campaign_id_for_run(connection, str(row[0])),
            "title": title,
            "content": content,
            "hashtags": generated_post.get("hashtags") or [],
            "images": _safe_images(product),
        }


def _extract_draft_id(draft_url: str, fallback: str) -> str:
    for pattern in (r"(?:logNo|draftId|postId)=([^&?#]+)", r"/(\d{6,})(?:[/?#]|$)"):
        match = re.search(pattern, draft_url)
        if match:
            return match.group(1)
    return fallback


def run_playwright_uploader(
    payload: dict[str, Any],
    config_path: str | Path = DEFAULT_CONFIG,
    node_path: str | Path = DEFAULT_NODE,
) -> dict[str, Any]:
    script = Path(__file__).with_name("naver_draft_uploader.mjs")
    with tempfile.TemporaryDirectory() as temp_dir:
        payload_path = Path(temp_dir) / "payload.json"
        result_path = Path(temp_dir) / "draft_result.json"
        payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        command = [
            str(node_path),
            str(script),
            "--config",
            str(config_path),
            "--payload",
            str(payload_path),
            "--output",
            str(result_path),
        ]
        completed = subprocess.run(
            command,
            check=False,
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if completed.returncode != 0:
            raise RuntimeError((completed.stderr or completed.stdout or "Naver draft upload failed.").strip())
        return json.loads(result_path.read_text(encoding="utf-8"))


def save_draft_result(
    db_path: str | Path,
    payload: dict[str, Any],
    result: dict[str, Any],
) -> dict[str, Any]:
    draft_url = str(result.get("draft_url") or "")
    draft_id = str(result.get("draft_id") or _extract_draft_id(draft_url, uuid.uuid4().hex))
    saved_at = str(result.get("saved_at") or utc_now())
    output = {
        "success": bool(result.get("success", True)),
        "draft_id": draft_id,
        "draft_url": draft_url,
        "saved_at": saved_at,
    }
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_draft_database(connection)
            connection.execute(
                """
                INSERT INTO draft_posts (
                    id, campaign_id, pipeline_run_id, title, draft_id, draft_url, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    payload.get("campaign_id") or "",
                    payload["pipeline_run_id"],
                    payload["title"],
                    draft_id,
                    draft_url,
                    saved_at,
                ),
            )
            log_upload(connection, "info", "Naver draft saved.", payload["pipeline_run_id"], output)
    return output


def upload_approved_draft(
    db_path: str | Path,
    pipeline_run_id: str | None = None,
    config_path: str | Path = DEFAULT_CONFIG,
    node_path: str | Path = DEFAULT_NODE,
    uploader_provider: UploaderProvider | None = None,
) -> dict[str, Any]:
    payload = load_approved_post(db_path, pipeline_run_id)
    try:
        raw_result = (
            uploader_provider(payload)
            if uploader_provider
            else run_playwright_uploader(payload, config_path=config_path, node_path=node_path)
        )
        if not raw_result.get("success", True):
            raise RuntimeError(str(raw_result.get("error") or "Naver draft upload failed."))
        return save_draft_result(db_path, payload, raw_result)
    except Exception as error:
        with closing(sqlite3.connect(db_path)) as connection:
            with connection:
                log_upload(
                    connection,
                    "error",
                    str(error),
                    payload.get("pipeline_run_id"),
                    {"title": payload.get("title")},
                )
        raise


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Upload an approved generated post to Naver Blog drafts.")
    parser.add_argument("--db", default="result/blog_analysis.db", help="SQLite database path")
    parser.add_argument("--pipeline-run-id", help="Specific approved generated post to upload")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="Naver uploader selector config")
    parser.add_argument("--node", default=str(DEFAULT_NODE), help="Node executable path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = upload_approved_draft(
        args.db,
        pipeline_run_id=args.pipeline_run_id,
        config_path=args.config,
        node_path=args.node,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

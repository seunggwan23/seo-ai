from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from blog_connector import (
    DEFAULT_NODE,
    initialize_connector_database,
    is_new_campaign,
    process_campaigns,
    run_playwright_collector,
)
from validation_engine import load_json


CollectorProvider = Callable[[], list[dict[str, Any]]]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def initialize_scheduler_database(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS scheduler_logs (
            id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            status TEXT NOT NULL,
            processed_count INTEGER NOT NULL DEFAULT 0,
            error_message TEXT
        )
        """
    )
    columns = {row[1] for row in connection.execute("PRAGMA table_info(scheduler_logs)").fetchall()}
    if "result_json" not in columns:
        connection.execute("ALTER TABLE scheduler_logs ADD COLUMN result_json TEXT")


def start_scheduler_log(db_path: str | Path, started_at: str) -> str:
    log_id = str(uuid.uuid4())
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_scheduler_database(connection)
            connection.execute(
                """
                INSERT INTO scheduler_logs (
                    id, started_at, status, processed_count, error_message, result_json
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (log_id, started_at, "running", 0, "", "{}"),
            )
    return log_id


def finish_scheduler_log(
    db_path: str | Path,
    log_id: str,
    finished_at: str,
    status: str,
    processed_count: int,
    error_message: str,
    result: dict[str, Any],
) -> None:
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_scheduler_database(connection)
            connection.execute(
                """
                UPDATE scheduler_logs
                SET finished_at = ?, status = ?, processed_count = ?,
                    error_message = ?, result_json = ?
                WHERE id = ?
                """,
                (
                    finished_at,
                    status,
                    processed_count,
                    error_message,
                    json.dumps(result, ensure_ascii=False),
                    log_id,
                ),
            )


def validate_schedule(schedule: dict[str, Any]) -> dict[str, Any]:
    schedule_type = str(schedule.get("type", "daily")).lower()
    if schedule_type == "daily":
        if not schedule.get("time"):
            raise ValueError("Daily schedule requires 'time' in HH:MM format.")
    elif schedule_type == "weekly":
        if not schedule.get("time") or not schedule.get("day_of_week"):
            raise ValueError("Weekly schedule requires 'day_of_week' and 'time'.")
    elif schedule_type == "cron":
        expression = str(schedule.get("expression", "")).strip()
        if len(expression.split()) != 5:
            raise ValueError("Cron schedule requires a 5-field expression.")
    else:
        raise ValueError("Schedule type must be daily, weekly, or cron.")
    return {"type": schedule_type, **schedule}


def schedule_to_cron(schedule: dict[str, Any]) -> str:
    schedule = validate_schedule(schedule)
    if schedule["type"] == "cron":
        return str(schedule["expression"])
    hour, minute = str(schedule["time"]).split(":")
    if schedule["type"] == "daily":
        return f"{int(minute)} {int(hour)} * * *"
    day_map = {
        "sun": 0,
        "sunday": 0,
        "mon": 1,
        "monday": 1,
        "tue": 2,
        "tuesday": 2,
        "wed": 3,
        "wednesday": 3,
        "thu": 4,
        "thursday": 4,
        "fri": 5,
        "friday": 5,
        "sat": 6,
        "saturday": 6,
    }
    day = str(schedule["day_of_week"]).lower()
    if day not in day_map:
        raise ValueError("Unsupported day_of_week. Use mon/tue/wed/thu/fri/sat/sun.")
    return f"{int(minute)} {int(hour)} * * {day_map[day]}"


def windows_task_command(
    schedule: dict[str, Any],
    python_path: str,
    scheduler_path: str,
    config_path: str,
    task_name: str = "SeoAiSchedulerV1",
) -> str:
    schedule = validate_schedule(schedule)
    command = f'\\"{python_path}\\" \\"{scheduler_path}\\" --config \\"{config_path}\\" --run-now'
    if schedule["type"] == "daily":
        return f'schtasks /Create /TN "{task_name}" /SC DAILY /ST {schedule["time"]} /TR "{command}" /F'
    if schedule["type"] == "weekly":
        day = str(schedule["day_of_week"]).upper()[:3]
        return f'schtasks /Create /TN "{task_name}" /SC WEEKLY /D {day} /ST {schedule["time"]} /TR "{command}" /F'
    return (
        "Windows Task Scheduler does not accept raw cron expressions. "
        "Use cron on Linux/macOS or convert the expression manually in Task Scheduler."
    )


def cron_line(schedule: dict[str, Any], python_path: str, scheduler_path: str, config_path: str) -> str:
    expression = schedule_to_cron(schedule)
    return f'{expression} "{python_path}" "{scheduler_path}" --config "{config_path}" --run-now'


def load_scheduler_config(path: str | Path) -> dict[str, Any]:
    config = load_json(path)
    validate_schedule(config.get("schedule", {"type": "daily", "time": "09:00"}))
    return config


def load_new_campaigns(
    db_path: str | Path,
    collector_provider: CollectorProvider | None,
    connector_config: str | Path,
    output_dir: str | Path,
    node_path: str | Path = DEFAULT_NODE,
) -> list[dict[str, Any]]:
    campaigns = (
        collector_provider()
        if collector_provider
        else run_playwright_collector(
            connector_config,
            Path(output_dir) / "raw_campaigns.json",
            Path(output_dir) / "images",
            node_path=node_path,
        )
    )
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_connector_database(connection)
        return [
            campaign
            for campaign in campaigns
            if is_new_campaign(connection, str(campaign.get("campaign_id", "")))
        ]


def process_campaign_with_retry(
    campaign: dict[str, Any],
    db_path: str | Path,
    rules: dict[str, Any],
    output_dir: str | Path,
    max_retries: int = 3,
    run_image_analysis: bool = True,
    image_provider=None,
) -> dict[str, Any]:
    errors = []
    for attempt in range(1, max_retries + 1):
        try:
            processed = process_campaigns(
                [campaign],
                db_path=db_path,
                rules=rules,
                output_dir=output_dir,
                run_auto_pipeline=True,
                run_image_analysis=run_image_analysis,
                image_provider=image_provider,
            )
            item = processed[0] if processed else {}
            return {
                "campaign_id": str(campaign.get("campaign_id", "")),
                "success": bool(item.get("pipeline_run_id")),
                "pipeline_run_id": item.get("pipeline_run_id"),
                "attempts": attempt,
                "error": "" if item.get("pipeline_run_id") else "Campaign was skipped or not generated.",
            }
        except Exception as error:
            errors.append(str(error))
    return {
        "campaign_id": str(campaign.get("campaign_id", "")),
        "success": False,
        "pipeline_run_id": None,
        "attempts": max_retries,
        "error": errors[-1] if errors else "Unknown error",
    }


def run_scheduler_once(
    config: dict[str, Any],
    collector_provider: CollectorProvider | None = None,
    image_provider=None,
) -> dict[str, Any]:
    started_at = utc_now()
    db_path = Path(config.get("db", "result/blog_analysis.db"))
    output_dir = Path(config.get("output_dir", "result/scheduler"))
    output_dir.mkdir(parents=True, exist_ok=True)
    log_id = start_scheduler_log(db_path, started_at)
    rules = load_json(config.get("rules", "result/blog_rules.json"))
    max_retries = int(config.get("max_retries", 3))
    results: list[dict[str, Any]] = []
    error_message = ""
    try:
        new_campaigns = load_new_campaigns(
            db_path,
            collector_provider,
            config.get("connector_config", "sample_data/connector_config.json"),
            output_dir,
            node_path=config.get("node", DEFAULT_NODE),
        )
        for campaign in new_campaigns:
            results.append(
                process_campaign_with_retry(
                    campaign,
                    db_path=db_path,
                    rules=rules,
                    output_dir=output_dir,
                    max_retries=max_retries,
                    run_image_analysis=bool(config.get("analyze_images", True)),
                    image_provider=image_provider,
                )
            )
        failed = [item for item in results if not item["success"]]
        status = "success" if not failed else "partial_failed"
    except Exception as error:
        new_campaigns = []
        failed = [{"error": str(error)}]
        status = "failed"
        error_message = str(error)
    finished_at = utc_now()
    generated_posts = sum(1 for item in results if item.get("success"))
    result = {
        "started_at": started_at,
        "finished_at": finished_at,
        "new_campaigns": len(new_campaigns),
        "generated_posts": generated_posts,
        "failed": len(failed),
        "campaign_results": results,
    }
    finish_scheduler_log(
        db_path,
        log_id,
        finished_at,
        status,
        generated_posts,
        error_message or "; ".join(item.get("error", "") for item in failed if item.get("error")),
        result,
    )
    return result


def latest_scheduler_log(db_path: str | Path) -> dict[str, Any] | None:
    if not Path(db_path).exists():
        return None
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_scheduler_database(connection)
        row = connection.execute(
            """
            SELECT id, started_at, finished_at, status, processed_count, error_message, result_json
            FROM scheduler_logs
            ORDER BY started_at DESC
            LIMIT 1
            """
        ).fetchone()
    if not row:
        return None
    return {
        "id": row[0],
        "started_at": row[1],
        "finished_at": row[2],
        "status": row[3],
        "processed_count": row[4],
        "error_message": row[5],
        "result": json.loads(row[6] or "{}"),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run or configure Scheduler V1.")
    parser.add_argument("--config", default="sample_data/scheduler_config.json", help="Scheduler config JSON")
    parser.add_argument("--run-now", action="store_true", help="Run the full pipeline now")
    parser.add_argument("--print-cron", action="store_true", help="Print cron line for this scheduler config")
    parser.add_argument("--print-windows-task", action="store_true", help="Print Windows Task Scheduler command")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_scheduler_config(args.config)
    scheduler_path = str(Path(__file__).resolve())
    python_path = sys.executable
    if args.print_cron:
        print(cron_line(config["schedule"], python_path, scheduler_path, str(Path(args.config).resolve())))
        return
    if args.print_windows_task:
        print(
            windows_task_command(
                config["schedule"],
                python_path,
                scheduler_path,
                str(Path(args.config).resolve()),
            )
        )
        return
    if args.run_now:
        print(json.dumps(run_scheduler_once(config), ensure_ascii=False, indent=2))
        return
    print(json.dumps({"schedule": config["schedule"], "status": "configured"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

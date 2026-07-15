from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from auto_pipeline import run_pipeline
from image_analyzer import analysis_to_product_fields, analyze_images
from validation_engine import load_json


DEFAULT_NODE = Path(
    r"C:\Users\Main\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe"
)


def initialize_connector_database(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS collected_campaigns (
            campaign_id TEXT PRIMARY KEY,
            detected_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            images_json TEXT NOT NULL,
            link TEXT NOT NULL,
            campaign_json TEXT NOT NULL,
            pipeline_run_id TEXT
        )
        """
    )


def is_new_campaign(connection: sqlite3.Connection, campaign_id: str) -> bool:
    initialize_connector_database(connection)
    return (
        connection.execute(
            "SELECT 1 FROM collected_campaigns WHERE campaign_id = ?", (campaign_id,)
        ).fetchone()
        is None
    )


def campaign_output(campaign: dict[str, Any]) -> dict[str, Any]:
    return {
        "campaign_id": str(campaign["campaign_id"]),
        "title": str(campaign.get("title", "")),
        "description": str(campaign.get("description", "")),
        "images": [str(image) for image in campaign.get("images", [])],
        "link": str(campaign.get("link", "")),
    }


def campaign_to_product(campaign: dict[str, Any]) -> dict[str, Any]:
    description = str(campaign.get("description", "")).strip()
    features = [
        part.strip(" -")
        for part in description.replace("\r", "\n").split("\n")
        if part.strip(" -")
    ]
    if len(features) <= 1:
        features = [part.strip() for part in description.split(".") if part.strip()]
    product = {
        "product_name": str(campaign.get("title", "")).strip(),
        "category": str(campaign.get("category") or "운동용품").strip(),
        "keyword": str(campaign.get("keyword") or campaign.get("title", "")).strip(),
        "features": features[:5],
        "description": description,
        "source_link": str(campaign.get("link", "")),
        "source_images": campaign.get("images", []),
    }
    image_analysis = campaign.get("image_analysis")
    if image_analysis:
        visual = analysis_to_product_fields(image_analysis)
        product["category"] = visual["category"] or product["category"]
        product["features"] = list(dict.fromkeys([*visual["features"], *product["features"]]))[:5]
        product["pros"] = visual["pros"][:3]
        product["usage_scenarios"] = visual["usage_scenarios"]
        product["materials"] = visual["materials"]
        product["colors"] = visual["colors"]
    return product


def save_campaign(
    connection: sqlite3.Connection,
    campaign: dict[str, Any],
    pipeline_run_id: str | None,
) -> None:
    initialize_connector_database(connection)
    now = datetime.now(timezone.utc).isoformat()
    output = campaign_output(campaign)
    connection.execute(
        """
        INSERT INTO collected_campaigns (
            campaign_id, detected_at, last_seen_at, title, description,
            images_json, link, campaign_json, pipeline_run_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(campaign_id) DO UPDATE SET
            last_seen_at=excluded.last_seen_at,
            title=excluded.title,
            description=excluded.description,
            images_json=excluded.images_json,
            link=excluded.link,
            campaign_json=excluded.campaign_json
        """,
        (
            output["campaign_id"],
            now,
            now,
            output["title"],
            output["description"],
            json.dumps(output["images"], ensure_ascii=False),
            output["link"],
            json.dumps(output, ensure_ascii=False),
            pipeline_run_id,
        ),
    )


def process_campaigns(
    campaigns: list[dict[str, Any]],
    db_path: str | Path,
    rules: dict[str, Any],
    output_dir: str | Path,
    run_auto_pipeline: bool = True,
    run_image_analysis: bool = False,
    image_provider=None,
) -> list[dict[str, Any]]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    processed = []
    for campaign in campaigns:
        with closing(sqlite3.connect(db_path)) as connection:
            with connection:
                initialize_connector_database(connection)
                new = is_new_campaign(connection, str(campaign["campaign_id"]))
        pipeline_result = None
        if new and run_image_analysis and campaign.get("images"):
            analysis = analyze_images(
                campaign["images"],
                db_path=db_path,
                output_path=output_dir / f"image_analysis-{campaign['campaign_id']}.json",
                campaign_id=str(campaign["campaign_id"]),
                provider=image_provider,
            )
            campaign = {**campaign, "image_analysis": analysis}
            (output_dir / "image_analysis.json").write_text(
                json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        if new and run_auto_pipeline:
            pipeline_result = run_pipeline(
                campaign_to_product(campaign),
                rules,
                db_path=db_path,
                output_path=output_dir / f"generated_post-{campaign['campaign_id']}.json",
            )
        with closing(sqlite3.connect(db_path)) as connection:
            with connection:
                save_campaign(
                    connection,
                    campaign,
                    pipeline_result["pipeline_run_id"] if pipeline_result else None,
                )
        output = campaign_output(campaign)
        (output_dir / f"campaign-{campaign['campaign_id']}.json").write_text(
            json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        processed.append(
            {
                **output,
                "is_new": new,
                "pipeline_run_id": pipeline_result["pipeline_run_id"] if pipeline_result else None,
            }
        )
    if processed:
        (output_dir / "campaign.json").write_text(
            json.dumps(campaign_output(processed[0]), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return processed


def run_playwright_collector(
    config_path: str | Path,
    raw_output: str | Path,
    images_dir: str | Path,
    node_path: str | Path = DEFAULT_NODE,
) -> list[dict[str, Any]]:
    script = Path(__file__).with_name("blog_connector_collector.mjs")
    command = [
        str(node_path),
        str(script),
        "--config",
        str(config_path),
        "--output",
        str(raw_output),
        "--images-dir",
        str(images_dir),
    ]
    subprocess.run(command, check=True, env=os.environ.copy())
    raw = load_json(raw_output)
    return raw.get("campaigns", [])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect campaigns with Playwright and run Auto Pipeline.")
    parser.add_argument("--config", required=True, help="Connector selector configuration JSON")
    parser.add_argument("--rules", required=True, help="Path to blog_rules.json")
    parser.add_argument("--db", default="result/blog_analysis.db", help="SQLite output path")
    parser.add_argument("--output-dir", default="result/connector", help="Collector output directory")
    parser.add_argument("--node", default=str(DEFAULT_NODE), help="Node executable path")
    parser.add_argument("--skip-pipeline", action="store_true", help="Collect only without Auto Pipeline")
    parser.add_argument("--analyze-images", action="store_true", help="Run OpenAI Vision image analysis before Auto Pipeline")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    campaigns = run_playwright_collector(
        args.config,
        output_dir / "raw_campaigns.json",
        output_dir / "images",
        args.node,
    )
    processed = process_campaigns(
        campaigns,
        db_path=args.db,
        rules=load_json(args.rules),
        output_dir=output_dir,
        run_auto_pipeline=not args.skip_pipeline,
        run_image_analysis=args.analyze_images,
    )
    print(json.dumps({"collected": len(processed), "campaigns": processed}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

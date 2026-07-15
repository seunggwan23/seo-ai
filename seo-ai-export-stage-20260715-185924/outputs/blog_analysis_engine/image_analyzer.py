from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import sqlite3
import urllib.request
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


ANALYSIS_KEYS = [
    "product_type",
    "features",
    "materials",
    "colors",
    "usage_scenarios",
    "selling_points",
]
SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def initialize_image_database(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS image_analyses (
            image_analysis_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            campaign_id TEXT,
            images_json TEXT NOT NULL,
            analysis_json TEXT NOT NULL,
            model TEXT NOT NULL
        )
        """
    )


def normalize_analysis(data: dict[str, Any]) -> dict[str, Any]:
    result = {"product_type": str(data.get("product_type", "")).strip()}
    for key in ANALYSIS_KEYS[1:]:
        value = data.get(key, [])
        result[key] = [str(item).strip() for item in value if str(item).strip()] if isinstance(value, list) else []
    return result


def encode_image(path: str | Path) -> dict[str, str]:
    path = Path(path)
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise ValueError(f"Unsupported image format: {path.suffix}")
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return {"type": "input_image", "image_url": f"data:{mime};base64,{encoded}", "detail": "low"}


def extract_json(text: str) -> dict[str, Any]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Vision response did not contain a JSON object.")
    return json.loads(text[start : end + 1])


def call_openai_vision(
    image_paths: list[str | Path],
    api_key: str | None = None,
    model: str = "gpt-4.1-mini",
) -> dict[str, Any]:
    api_key = api_key or os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY is required for Vision analysis.")
    content: list[dict[str, Any]] = [
        {
            "type": "input_text",
            "text": (
                "여러 제품 이미지를 종합 분석하라. 시각적으로 근거 있는 사실만 추론하라. "
                "JSON만 반환하라: product_type string, features array, materials array, "
                "colors array, usage_scenarios array, selling_points array."
            ),
        }
    ]
    content.extend(encode_image(path) for path in image_paths)
    payload = json.dumps(
        {"model": model, "input": [{"role": "user", "content": content}]},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        body = json.loads(response.read().decode("utf-8"))
    output_text = "".join(
        item.get("text", "")
        for output in body.get("output", [])
        for item in output.get("content", [])
        if item.get("type") == "output_text"
    )
    return normalize_analysis(extract_json(output_text))


def save_analysis(
    db_path: str | Path,
    analysis_id: str,
    created_at: str,
    campaign_id: str,
    image_paths: list[str | Path],
    analysis: dict[str, Any],
    model: str,
) -> None:
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_image_database(connection)
            connection.execute(
                "INSERT INTO image_analyses VALUES (?, ?, ?, ?, ?, ?)",
                (
                    analysis_id,
                    created_at,
                    campaign_id,
                    json.dumps([str(path) for path in image_paths], ensure_ascii=False),
                    json.dumps(analysis, ensure_ascii=False),
                    model,
                ),
            )


def analyze_images(
    image_paths: list[str | Path],
    db_path: str | Path,
    output_path: str | Path,
    campaign_id: str = "",
    model: str = "gpt-4.1-mini",
    provider: Callable[[list[str | Path]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if not image_paths:
        raise ValueError("At least one product image is required.")
    analysis = normalize_analysis((provider or (lambda paths: call_openai_vision(paths, model=model)))(image_paths))
    analysis_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    save_analysis(db_path, analysis_id, created_at, campaign_id, image_paths, analysis, model)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")
    return analysis


def analysis_to_product_fields(analysis: dict[str, Any]) -> dict[str, Any]:
    return {
        "category": analysis.get("product_type") or "운동용품",
        "features": analysis.get("features", []),
        "pros": analysis.get("selling_points", []),
        "usage_scenarios": analysis.get("usage_scenarios", []),
        "materials": analysis.get("materials", []),
        "colors": analysis.get("colors", []),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Analyze product images with OpenAI Vision.")
    parser.add_argument("--images-dir", required=True)
    parser.add_argument("--db", default="result/blog_analysis.db")
    parser.add_argument("--output", default="result/image_analysis.json")
    parser.add_argument("--campaign-id", default="")
    parser.add_argument("--model", default="gpt-4.1-mini")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    paths = sorted(path for path in Path(args.images_dir).iterdir() if path.suffix.lower() in SUPPORTED_SUFFIXES)
    print(json.dumps(analyze_images(paths, args.db, args.output, args.campaign_id, args.model), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

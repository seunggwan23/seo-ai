from __future__ import annotations

import random
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from writer_engine import (
    build_content,
    build_photo_captions,
    fit_body_length,
    make_hashtags,
    normalize_product,
    sanitize,
    sentence,
    unique,
    with_particle,
)


ARTICLE_TYPES = {
    "problem_solution": "A. 문제 해결형",
    "usage_review": "B. 실사용 후기형",
    "comparison_review": "C. 비교 리뷰형",
    "beginner_guide": "D. 입문자 가이드형",
    "routine_share": "E. 운동 루틴 공유형",
}


def initialize_writer_history(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS writer_pattern_history (
            history_id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            pipeline_run_id TEXT,
            article_type TEXT NOT NULL,
            product_name TEXT NOT NULL
        )
        """
    )


def latest_article_type(db_path: str | Path | None) -> str | None:
    if not db_path or not Path(db_path).exists():
        return None
    with closing(sqlite3.connect(db_path)) as connection:
        initialize_writer_history(connection)
        row = connection.execute(
            "SELECT article_type FROM writer_pattern_history ORDER BY history_id DESC LIMIT 1"
        ).fetchone()
    return row[0] if row else None


def save_article_type(
    db_path: str | Path,
    article_type: str,
    product_name: str,
    pipeline_run_id: str | None = None,
) -> None:
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_writer_history(connection)
            connection.execute(
                "INSERT INTO writer_pattern_history (created_at, pipeline_run_id, article_type, product_name) VALUES (?, ?, ?, ?)",
                (datetime.now(timezone.utc).isoformat(), pipeline_run_id, article_type, product_name),
            )


def choose_article_type(previous_type: str | None = None, rng: random.Random | None = None) -> str:
    rng = rng or random.SystemRandom()
    candidates = [article_type for article_type in ARTICLE_TYPES if article_type != previous_type]
    return rng.choice(candidates)


def make_titles_v3(product: dict[str, Any], article_type: str) -> list[str]:
    keyword = product["keyword"]
    name = product["name"]
    category = product["category"]
    feature = product["features"][0]
    templates = {
        "problem_solution": [
            f"{keyword} 불편함 줄이는 법, {name} 사용 후기",
            f"운동 중 불편했던 점, {name}으로 확인한 3가지",
            f"{keyword} 선택 전 체크할 문제와 해결 포인트",
            f"{name} 후기, 운동 흐름을 방해한 부분 줄이기",
            f"{keyword} 사용 전 고민과 실제 해결 과정",
            f"[문제 해결] {name} 장점 3가지와 아쉬운 점",
            f"{keyword} 고를 때 놓치기 쉬운 불편함 3가지",
            f"{name} 직접 사용 후 달라진 운동 준비 과정",
            f"{category} 추천 전 확인한 문제 해결 기준",
            f"{keyword} 후기, {feature} 중심으로 살펴보기",
        ],
        "usage_review": [
            f"{name} 직접 사용 후기, 장단점 정리",
            f"{keyword} 후기, 여러 번 써보고 확인한 3가지",
            f"[실사용 후기] {name} 누구에게 맞을까?",
            f"{keyword} 추천 전 직접 확인한 사용감",
            f"{name} 착용 후기와 아쉬웠던 점",
            f"{keyword} 실제 사용 후 체크한 포인트",
            f"{name} 후기, 운동 루틴에 넣어본 결과",
            f"{keyword} 사용 후기, 편했던 점 3가지",
            f"{category} 실사용 리뷰, {name} 선택 기준",
            f"{keyword} 후기, {feature} 사용감 확인",
        ],
        "comparison_review": [
            f"{keyword} 비교 리뷰, {name} 선택 기준 3가지",
            f"{name} 비교 전 살펴볼 장점과 단점",
            f"[비교 리뷰] {keyword} 고를 때 확인할 포인트",
            f"{keyword} 비교, 어떤 상황에 {name}이 맞을까?",
            f"{category} 비교 기준과 {name} 사용 후기",
            f"{name} 후기, 스펙보다 먼저 본 3가지",
            f"{keyword} 선택 기준, 사용 환경별 차이",
            f"{name} 비교 리뷰, 입문자가 확인할 점",
            f"{keyword} 추천 전 장단점 비교하기",
            f"{keyword} 비교 후기, {feature} 중심 점검",
        ],
        "beginner_guide": [
            f"{keyword} 입문자 가이드, 처음 고를 때 3가지",
            f"{name} 초보 사용자를 위한 선택 기준",
            f"[입문 가이드] {keyword} 고르는 법",
            f"{keyword} 처음 살 때 확인할 장점과 단점",
            f"{category} 입문자가 알아둘 {name} 사용법",
            f"{name} 후기, 초보자가 놓치기 쉬운 부분",
            f"{keyword} 추천 대상과 첫 사용 체크포인트",
            f"{name} 입문 가이드, 운동 루틴에 넣는 법",
            f"{keyword} 시작 전 확인한 선택 기준",
            f"{keyword} 초보 가이드, {feature} 살펴보기",
        ],
        "routine_share": [
            f"{name} 활용한 운동 루틴 공유",
            f"{keyword} 사용 후기, 운동 루틴에 넣는 법",
            f"[루틴 공유] {name} 언제 사용하면 좋을까?",
            f"{keyword} 추천, 주간 운동 루틴 활용법",
            f"{name} 후기, 준비부터 정리까지 루틴 기록",
            f"{keyword} 운동 전후 사용 포인트 3가지",
            f"{category} 루틴에 {name} 활용하기",
            f"{keyword} 직접 사용하며 정리한 운동 흐름",
            f"{name} 루틴 공유, 누구에게 맞을까?",
            f"{keyword} 후기, {feature} 활용 포인트",
        ],
    }
    return unique(sanitize(title) for title in templates[article_type])[:10]


def shared_sections(product: dict[str, Any]) -> dict[str, list[str]]:
    name = product["name"]
    name_object = with_particle(name, "을", "를")
    name_topic = with_particle(name, "은", "는")
    features = ", ".join(product["features"][:4])
    captions = [f"[사진 {index}: {caption}]" for index, caption in enumerate(build_photo_captions(product), 1)]
    pros = []
    pro_details = [
        "운동을 시작하기 전에 준비 시간이 길어지지 않아 루틴을 이어 가기 수월했습니다.",
        "몇 차례 사용하면서 어떤 상황에서 활용할지 판단하기 쉬웠습니다.",
        "사용 후 정리 과정까지 고려했을 때 일상 운동에 넣기 부담스럽지 않았습니다.",
    ]
    for index, pro in enumerate(product["pros"][:3], 1):
        pros.extend([f"### {index}. {sanitize(pro)}", pro_details[index - 1]])
    targets = [f"- {sanitize(target)}" for target in product["targets"]]
    return {
        "intro": ["## 개인 경험 도입", sentence(product["experience"]), f"{name_object} 실제 운동 흐름에 넣어 사용감을 확인했습니다."],
        "problem": ["## 문제 상황", sentence(product["problem"]), "준비 과정, 사용 중 불편함, 사용 후 정리 과정을 나누어 살펴봤습니다."],
        "product": ["## 제품 소개", f"{name_topic} {product['category']} 카테고리의 운동용품입니다. 주요 구성은 {features}입니다.", sentence(product["usage"]), *captions],
        "pros": ["## 장점 3개", *pros],
        "cons": ["## 단점 1개", f"### 1. {sanitize(product['cons'][0])}", "사용 목적과 환경에 따라 만족도는 달라질 수 있습니다."],
        "targets": ["## 추천 대상", f"{name_topic} 다음과 같은 분들이 살펴볼 만합니다.", *targets],
        "finish": ["## 마무리", f"{name_object} 고를 때는 장점뿐 아니라 사용 빈도와 보관 환경을 함께 비교해 보세요."],
    }


def build_content_v3(product: dict[str, Any], article_type: str) -> str:
    sections = shared_sections(product)
    arrangements = {
        "problem_solution": ["intro", "problem", "product", "pros", "cons", "targets", "finish"],
        "usage_review": ["intro", "product", "pros", "cons", "problem", "targets", "finish"],
        "comparison_review": ["intro", "problem", "pros", "cons", "product", "targets", "finish"],
        "beginner_guide": ["intro", "problem", "targets", "product", "pros", "cons", "finish"],
        "routine_share": ["intro", "product", "problem", "pros", "targets", "cons", "finish"],
    }
    leads = {
        "problem_solution": "이번 글은 운동 중 불편함을 어떤 기준으로 줄일 수 있는지 중심으로 정리했습니다.",
        "usage_review": "이번 글은 여러 번 사용하면서 느낀 부분을 시간 순서에 가깝게 정리했습니다.",
        "comparison_review": "이번 글은 눈에 띄는 문구보다 실제 비교 기준을 중심으로 정리했습니다.",
        "beginner_guide": "이번 글은 처음 운동용품을 고르는 분이 확인할 기준을 중심으로 정리했습니다.",
        "routine_share": "이번 글은 운동 전 준비부터 사용 후 정리까지 루틴 흐름을 중심으로 정리했습니다.",
    }
    lines = [f"## 글 유형\n{ARTICLE_TYPES[article_type]}", leads[article_type], ""]
    for section_name in arrangements[article_type]:
        lines.extend(sections[section_name])
        lines.append("")
    return fit_body_length("\n".join(lines).strip(), product)


def generate_v3(
    rules: dict[str, Any],
    product_data: dict[str, Any],
    previous_type: str | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    product = normalize_product(product_data)
    article_type = choose_article_type(previous_type, rng)
    content = build_content_v3(product, article_type)
    return {
        "article_type": article_type,
        "article_type_label": ARTICLE_TYPES[article_type],
        "title_candidates": make_titles_v3(product, article_type),
        "content": content,
        "hashtags": make_hashtags(product, rules),
    }

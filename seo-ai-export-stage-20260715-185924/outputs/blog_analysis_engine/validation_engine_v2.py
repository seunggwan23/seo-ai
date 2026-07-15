from __future__ import annotations

import argparse
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from statistics import mean, median
from typing import Any

from validation_engine import (
    AI_STYLE_PHRASES,
    OVERSELL_PHRASES,
    add_issue,
    clamp,
    evaluate_naturalness,
    evaluate_seo,
    evaluate_title,
    extract_primary_keyword,
    load_json,
    repeated_phrases,
    sentences,
    tokenize,
    without_photo_captions,
)


FIRSTHAND_MARKERS = {
    "직접",
    "사용해",
    "착용",
    "써보",
    "확인했습니다",
    "느꼈",
    "살펴봤",
    "해보니",
    "사용하면서",
}
SPECIFICITY_PATTERNS = {
    "number": re.compile(r"\d+(?:km|KM|회|분|시간|주|일|개|장|%)?"),
    "routine": re.compile(r"(러닝|운동|등산|홈트|헬스).{0,12}(루틴|횟수|거리|시간|주)"),
    "context": re.compile(r"(퇴근 후|주말|운동 전|운동 후|처음|며칠|몇 차례|장거리|평소)"),
}
TRUST_MARKERS = {
    "단점",
    "아쉬운",
    "달라질 수",
    "확인",
    "비교",
    "선택 기준",
    "사용 환경",
    "운동 목적",
    "보관",
}
ENGAGEMENT_MARKERS = {"문제 상황", "장점", "단점", "추천 대상", "체크포인트", "마무리"}
GENERIC_AI_ENDINGS = {
    "중요합니다",
    "좋습니다",
    "권장합니다",
    "추천합니다",
    "확인해 보세요",
    "참고해 주세요",
}


def range_similarity(value: int, low: int, high: int) -> int:
    if low <= value <= high:
        return 100
    distance = low - value if value < low else value - high
    tolerance = max(high - low, round((low + high) / 2 * 0.3), 5)
    return clamp(100 - (distance / tolerance) * 35)


def load_benchmark(db_path: str | Path | None, rules: dict[str, Any]) -> dict[str, Any]:
    rule_features = rules.get("blog_writing_rules", {}).get("top_post_features", {})
    benchmark = {
        "source": "rules_json",
        "limitation": "기존 원문이 SQLite에 없어 제목, 카테고리, 조회수, 길이 특성을 비교합니다.",
        "sample_size": int(rule_features.get("sample_size", 0)),
        "title_length": rule_features.get("title_length", {}),
        "body_length": rule_features.get("body_length", {}),
        "average_views": rule_features.get("average_views", 0),
        "top_titles": [],
        "top_categories": [],
    }
    if not db_path or not Path(db_path).exists():
        return benchmark
    with closing(sqlite3.connect(db_path)) as connection:
        try:
            latest = connection.execute(
                "SELECT run_id FROM analysis_runs ORDER BY generated_at DESC LIMIT 1"
            ).fetchone()
        except sqlite3.OperationalError:
            return benchmark
        if not latest:
            return benchmark
        rows = connection.execute(
            """
            SELECT title, category, views, title_length, body_length
            FROM posts
            WHERE run_id = ?
            ORDER BY views DESC
            """,
            (latest[0],),
        ).fetchall()
    if not rows:
        return benchmark
    top_count = max(1, round(len(rows) * 0.25))
    top_rows = rows[:top_count]
    title_lengths = [row[3] for row in top_rows]
    body_lengths = [row[4] for row in top_rows]
    categories = Counter(row[1] for row in top_rows)
    return {
        **benchmark,
        "source": "sqlite_latest_run",
        "sample_size": len(top_rows),
        "title_length": {
            "min": min(title_lengths),
            "median": round(median(title_lengths), 1),
            "max": max(title_lengths),
        },
        "body_length": {
            "min": min(body_lengths),
            "median": round(median(body_lengths), 1),
            "max": max(body_lengths),
        },
        "average_views": round(mean(row[2] for row in top_rows), 1),
        "top_titles": [row[0] for row in top_rows[:5]],
        "top_categories": [{"category": name, "count": count} for name, count in categories.most_common()],
    }


def compare_with_benchmark(
    title: str,
    content: str,
    benchmark: dict[str, Any],
    issues: list[dict[str, str]],
) -> dict[str, Any]:
    title_range = benchmark.get("title_length") or {}
    body_range = benchmark.get("body_length") or {}
    title_low = int(title_range.get("min", 15))
    title_high = max(int(title_range.get("max", 35)), title_low)
    body_low = int(body_range.get("min", 1200))
    body_high = max(int(body_range.get("max", 2200)), body_low)
    sample_size = int(benchmark.get("sample_size", 0))
    body_median = float(body_range.get("median", 0))
    confidence = min(1.0, sample_size / 10)
    if body_median < 500:
        confidence *= 0.25
    title_similarity = range_similarity(len(title), title_low, title_high)
    body_similarity = range_similarity(len(content), body_low, body_high)
    pattern_similarity = 100 if re.search(r"\d", title) else 75
    score = clamp(title_similarity * 0.35 + body_similarity * 0.45 + pattern_similarity * 0.2)
    if body_similarity < 65:
        add_issue(
            issues,
            "benchmark",
            "low",
            "생성 글 길이가 기존 고성과 글의 저장된 길이 특성과 차이가 큽니다.",
            "현재 블로그의 운영 전략을 고려해 글 길이 기준을 다시 확인하세요.",
        )
    return {
        "score": score,
        "title_length_similarity": title_similarity,
        "body_length_similarity": body_similarity,
        "title_pattern_similarity": pattern_similarity,
        "confidence": round(confidence, 2),
        "benchmark": benchmark,
    }


def evaluate_naturalness_v2(content: str, issues: list[dict[str, str]]) -> dict[str, Any]:
    base = evaluate_naturalness(content, issues)
    prose = without_photo_captions(content)
    sentence_list = sentences(prose)
    tokens = tokenize(prose)
    endings = Counter(
        match.group(1)
        for match in re.finditer(r"([가-힣A-Za-z0-9 ]{2,18}(?:습니다|세요|입니다|했어요|봤습니다))[.!?]?", prose)
    )
    repeated_endings = [{"ending": ending, "count": count} for ending, count in endings.items() if count >= 3]
    generic_phrases = sorted(phrase for phrase in GENERIC_AI_ENDINGS if phrase in prose)
    repeats = repeated_phrases(tokens, size=4)
    score = base["score"]
    score -= min(18, len(repeated_endings) * 6)
    score -= min(12, len(generic_phrases) * 3)
    score -= min(18, len(repeats) * 6)
    if repeated_endings:
        add_issue(issues, "natural", "medium", "비슷한 문장 종결 표현이 반복됩니다.", "문장 끝맺음과 길이를 섞어 리듬을 자연스럽게 조정하세요.")
    if len(generic_phrases) >= 3:
        add_issue(issues, "natural", "low", "일반적인 설명 문구 비중이 높습니다.", "실제로 관찰한 상황과 느낌으로 일부 문장을 교체하세요.")
    return {
        **base,
        "score": clamp(score),
        "method": "enhanced_heuristic",
        "generic_ai_phrases": generic_phrases,
        "repeated_endings": repeated_endings,
        "repeated_four_word_phrases": [{"phrase": phrase, "count": count} for phrase, count in repeats],
        "note": "GPT 문체 여부를 확정하지 않고 기계적으로 보이는 패턴의 위험도를 평가합니다.",
    }


def evaluate_advertising(content: str, title: str, issues: list[dict[str, str]]) -> dict[str, Any]:
    text = f"{title}\n{content}"
    phrases = sorted(phrase for phrase in OVERSELL_PHRASES if phrase in text)
    exclamation_count = text.count("!")
    discount_mentions = len(re.findall(r"\d+\s*%|할인|특가|이벤트", text))
    score = clamp(100 - len(phrases) * 18 - max(0, exclamation_count - 2) * 4 - discount_mentions * 6)
    if phrases or exclamation_count > 4 or discount_mentions > 2:
        add_issue(issues, "advertising", "high", "광고성 표현이 과도할 가능성이 있습니다.", "과장, 할인, 반복적인 감탄 표현을 줄이고 사용 경험을 중심으로 작성하세요.")
    return {
        "score": score,
        "oversell_phrases": phrases,
        "exclamation_count": exclamation_count,
        "discount_mentions": discount_mentions,
    }


def evaluate_experience(content: str, issues: list[dict[str, str]]) -> dict[str, Any]:
    prose = without_photo_captions(content)
    firsthand = sorted(marker for marker in FIRSTHAND_MARKERS if marker in prose)
    specifics = {name: len(pattern.findall(prose)) for name, pattern in SPECIFICITY_PATTERNS.items()}
    has_intro = "## 개인 경험 도입" in content
    has_problem = "## 문제 상황" in content
    has_usage = bool(re.search(r"(사용|착용|운동).{0,30}(확인|살펴|느꼈|편했|불편)", prose))
    has_cons = "## 단점" in content
    photo_count = content.count("[사진 ")
    score = 0
    score += min(24, len(firsthand) * 4)
    score += min(22, sum(specifics.values()) * 3)
    score += 12 if has_intro else 0
    score += 12 if has_problem else 0
    score += 12 if has_usage else 0
    score += 8 if has_cons else 0
    score += 10 if photo_count >= 8 else photo_count
    if len(firsthand) < 2 or sum(specifics.values()) < 3:
        add_issue(issues, "experience", "medium", "실사용 후기의 구체성이 부족합니다.", "사용 기간, 운동 거리, 사용 상황, 몸으로 느낀 차이를 구체적으로 추가하세요.")
    return {
        "score": clamp(score),
        "firsthand_markers": firsthand,
        "specificity_signals": specifics,
        "has_experience_intro": has_intro,
        "has_problem_context": has_problem,
        "has_usage_observation": has_usage,
        "photo_caption_count": photo_count,
    }


def evaluate_trust(
    content: str,
    experience: dict[str, Any],
    advertising: dict[str, Any],
    issues: list[dict[str, str]],
) -> dict[str, Any]:
    markers = sorted(marker for marker in TRUST_MARKERS if marker in content)
    has_cons = "## 단점" in content
    has_targets = "## 추천 대상" in content and len(re.findall(r"^-\s+.+$", content, re.MULTILINE)) >= 2
    score = 0
    score += min(28, len(markers) * 4)
    score += 20 if experience["score"] >= 70 else 10 if experience["score"] >= 45 else 0
    score += 15 if has_cons else 0
    score += 15 if has_targets else 0
    score += round(advertising["score"] * 0.22)
    if not has_cons:
        add_issue(issues, "trust", "high", "신뢰를 높이는 아쉬운 점이 없습니다.", "적합하지 않은 상황이나 실제 단점을 한 가지 이상 적으세요.")
    if len(markers) < 4:
        add_issue(issues, "trust", "medium", "구매 판단에 필요한 근거가 부족합니다.", "비교 기준, 사용 환경, 운동 목적을 더 명확히 설명하세요.")
    return {
        "score": clamp(score),
        "method": "E-E-A-T heuristic",
        "trust_markers": markers,
        "balanced_review": has_cons,
        "clear_recommendation_targets": has_targets,
        "advertising_safety_score": advertising["score"],
    }


def evaluate_engagement(
    content: str,
    benchmark_comparison: dict[str, Any],
    issues: list[dict[str, str]],
) -> dict[str, Any]:
    prose = without_photo_captions(content)
    sentence_count = len(sentences(prose))
    heading_count = len(re.findall(r"^##\s+", content, re.MULTILINE))
    bullet_count = len(re.findall(r"^-\s+", content, re.MULTILINE))
    photo_count = content.count("[사진 ")
    markers = sorted(marker for marker in ENGAGEMENT_MARKERS if marker in content)
    score = 0
    score += 25 if 1500 <= len(content) <= 2200 else 15 if 1000 <= len(content) <= 2600 else 5
    score += min(18, heading_count * 2)
    score += min(10, bullet_count * 3)
    score += min(12, photo_count)
    score += min(20, len(markers) * 3)
    confidence = benchmark_comparison["confidence"]
    adjusted_similarity = 70 + (benchmark_comparison["body_length_similarity"] - 70) * confidence
    score += round(adjusted_similarity * 0.15)
    if heading_count < 5 or sentence_count < 15:
        add_issue(issues, "engagement", "medium", "체류시간을 높일 읽기 흐름이 약합니다.", "소제목, 사진 설명, 짧은 문단을 활용해 스크롤 흐름을 개선하세요.")
    return {
        "score": clamp(score),
        "method": "content_structure_prediction",
        "body_length": len(content),
        "sentence_count": sentence_count,
        "heading_count": heading_count,
        "bullet_count": bullet_count,
        "photo_caption_count": photo_count,
        "engagement_markers": markers,
        "note": "실제 체류시간 데이터가 없는 경우 콘텐츠 구조를 기반으로 예측합니다.",
    }


def validate_v2(
    writer_output: dict[str, Any],
    rules: dict[str, Any] | None = None,
    product: dict[str, Any] | None = None,
    keyword: str = "",
    selected_title: str = "",
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    rules = rules or {}
    content = str(writer_output.get("content", "")).strip()
    title_candidates = writer_output.get("title_candidates") or []
    title = selected_title.strip() or (str(title_candidates[0]).strip() if title_candidates else "")
    primary_keyword = extract_primary_keyword(writer_output, product, keyword)
    if not title:
        raise ValueError("A title is required for validation.")
    if not content:
        raise ValueError("Content is required for validation.")
    issues: list[dict[str, str]] = []
    benchmark = load_benchmark(db_path, rules)
    title_result = evaluate_title(title, primary_keyword, rules, issues)
    seo_result = evaluate_seo(content, primary_keyword, issues)
    benchmark_result = compare_with_benchmark(title, content, benchmark, issues)
    natural_result = evaluate_naturalness_v2(content, issues)
    advertising_result = evaluate_advertising(content, title, issues)
    experience_result = evaluate_experience(content, issues)
    trust_result = evaluate_trust(content, experience_result, advertising_result, issues)
    engagement_result = evaluate_engagement(content, benchmark_result, issues)
    benchmark_weight = 0.2 * benchmark_result["confidence"]
    seo_score = clamp(
        seo_result["score"] * (1 - benchmark_weight) + benchmark_result["score"] * benchmark_weight
    )
    return {
        "seo_score": seo_score,
        "natural_score": natural_result["score"],
        "experience_score": experience_result["score"],
        "trust_score": trust_result["score"],
        "engagement_score": engagement_result["score"],
        "issues": issues,
        "details": {
            "keyword": primary_keyword,
            "selected_title": title,
            "title": title_result,
            "seo": seo_result,
            "high_performance_comparison": benchmark_result,
            "natural": natural_result,
            "advertising": advertising_result,
            "experience": experience_result,
            "trust": trust_result,
            "engagement": engagement_result,
        },
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate Writer Engine V2 draft quality.")
    parser.add_argument("--input", required=True, help="Path to Writer Engine output JSON")
    parser.add_argument("--rules", help="Path to blog_rules.json")
    parser.add_argument("--product", help="Path to product JSON")
    parser.add_argument("--db", help="Path to blog_analysis.db")
    parser.add_argument("--keyword", default="", help="Override primary SEO keyword")
    parser.add_argument("--title", default="", help="Override selected title")
    parser.add_argument("--output", default="validation_result_v2.json", help="Validation JSON output path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = validate_v2(
        load_json(args.input),
        rules=load_json(args.rules) if args.rules else {},
        product=load_json(args.product) if args.product else None,
        keyword=args.keyword,
        selected_title=args.title,
        db_path=args.db,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

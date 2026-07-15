from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from validation_engine import load_json


TOKEN_PATTERN = re.compile(r"[가-힣A-Za-z0-9]+")
EXPERIENCE_PATTERNS = [
    re.compile(r"주\s*\d+\s*회"),
    re.compile(r"\d+\s*(?:kg|KG|킬로|키로)"),
    re.compile(r"\d+\s*(?:km|KM|킬로미터)"),
    re.compile(r"(?:하프|풀)?마라톤"),
    re.compile(r"러닝|조깅|등산|헬스|홈트|크로스핏|필라테스|요가|수영|사이클"),
    re.compile(r"벤치프레스|스쿼트|데드리프트|턱걸이|푸시업|플랭크"),
]
AD_PHRASES = [
    "무조건",
    "역대급",
    "강력 추천",
    "필수템",
    "인생템",
    "최고",
    "구매하세요",
    "안 사면 손해",
    "완벽한",
]
CON_WORDS = ["아쉬", "단점", "불편", "무겁", "비싸", "번거", "헐겁", "딱딱", "미끄"]
STOPWORDS = {
    "그리고",
    "하지만",
    "그래서",
    "제품",
    "사용",
    "후기",
    "운동",
    "정말",
    "있는",
    "없는",
    "이번",
    "제가",
    "the",
    "and",
    "for",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_human_reviews(path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(path, encoding="utf-8-sig")
    if frame.empty:
        raise ValueError("human_review.csv must contain at least one review.")
    normalized = frame.fillna("")
    normalized.columns = [str(column).strip() for column in normalized.columns]
    return normalized


def first_column(frame: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    lowered = {column.lower(): column for column in frame.columns}
    for candidate in candidates:
        if candidate.lower() in lowered:
            return lowered[candidate.lower()]
    return None


def review_texts(frame: pd.DataFrame) -> list[str]:
    title_col = first_column(frame, ("title", "subject", "제목"))
    content_col = first_column(frame, ("content", "body", "review", "본문", "후기"))
    texts = []
    for _, row in frame.iterrows():
        parts = []
        if title_col:
            parts.append(str(row[title_col]))
        if content_col:
            parts.append(str(row[content_col]))
        if not parts:
            parts = [str(value) for value in row.values]
        texts.append(" ".join(part for part in parts if part).strip())
    return [text for text in texts if text]


def tokenize(text: str) -> list[str]:
    return [
        token.lower()
        for token in TOKEN_PATTERN.findall(text)
        if len(token) >= 2 and token.lower() not in STOPWORDS
    ]


def sentence_candidates(text: str) -> list[str]:
    return [
        sentence.strip()
        for sentence in re.split(r"(?<=[.!?。])\s+|\n+", text)
        if len(sentence.strip()) >= 12
    ]


def extract_experience_examples(texts: list[str], limit: int = 12) -> list[str]:
    examples = []
    for text in texts:
        for sentence in sentence_candidates(text):
            if any(pattern.search(sentence) for pattern in EXPERIENCE_PATTERNS):
                examples.append(sentence[:120])
    return list(dict.fromkeys(examples))[:limit]


def extract_con_examples(texts: list[str], limit: int = 8) -> list[str]:
    examples = []
    for text in texts:
        for sentence in sentence_candidates(text):
            if any(word in sentence for word in CON_WORDS):
                examples.append(sentence[:120])
    return list(dict.fromkeys(examples))[:limit]


def advertising_profile(texts: list[str]) -> dict[str, Any]:
    counts = Counter()
    for text in texts:
        for phrase in AD_PHRASES:
            counts[phrase] += text.count(phrase)
    total = max(sum(len(text) for text in texts), 1)
    return {
        "blocked_phrases": AD_PHRASES,
        "observed_counts": dict(counts),
        "max_ad_phrase_per_1000_chars": 1,
        "tone_rule": "Avoid hard-selling language; write as a measured personal review.",
        "observed_density": round(sum(counts.values()) / total * 1000, 2),
    }


def repeated_phrases(texts: list[str], limit: int = 20) -> list[str]:
    counts = Counter()
    for text in texts:
        tokens = tokenize(text)
        for size in (2, 3, 4):
            for index in range(0, max(len(tokens) - size + 1, 0)):
                phrase = " ".join(tokens[index : index + size])
                counts[phrase] += 1
    return [phrase for phrase, count in counts.most_common(limit) if count >= 3]


def product_structure_rules(frame: pd.DataFrame, performance_report: dict[str, Any]) -> dict[str, Any]:
    category_col = first_column(frame, ("category", "product_type", "카테고리", "제품군"))
    text_col = first_column(frame, ("content", "body", "review", "본문", "후기"))
    category_words: dict[str, Counter] = {}
    if category_col:
        for _, row in frame.iterrows():
            category = str(row[category_col]).strip() or "default"
            text = str(row[text_col]) if text_col else " ".join(str(value) for value in row.values)
            category_words.setdefault(category, Counter()).update(tokenize(text))
    top_article_types = list(
        performance_report.get("top_post_analysis", {}).get("article_types", {}).keys()
    )
    default_order = [
        "personal_experience_intro",
        "problem_context",
        "product_fit",
        "three_advantages",
        "one_natural_con",
        "recommended_for",
        "closing_review",
    ]
    rules = {
        "default": {
            "preferred_article_types": top_article_types or ["usage_review", "problem_solution", "routine_share"],
            "section_order": default_order,
        }
    }
    for category, words in category_words.items():
        common = [word for word, _ in words.most_common(8)]
        if any(word in common for word in ("러닝", "마라톤", "무릎", "발목", "쿠션")):
            article_types = ["routine_share", "usage_review", "problem_solution"]
        elif any(word in common for word in ("헬스", "벤치프레스", "스쿼트", "kg", "그립")):
            article_types = ["comparison_review", "usage_review", "problem_solution"]
        elif any(word in common for word in ("초보", "입문", "처음")):
            article_types = ["beginner_guide", "usage_review", "problem_solution"]
        else:
            article_types = top_article_types or ["usage_review", "comparison_review", "problem_solution"]
        rules[category] = {
            "preferred_article_types": article_types,
            "category_keywords": common,
            "section_order": default_order,
        }
    return rules


def actual_review_ratio(texts: list[str]) -> dict[str, Any]:
    markers = ["제가", "직접", "써보", "해보", "느꼈", "불편", "아쉬", "운동할 때", "루틴", "기록"]
    marker_hits = sum(1 for text in texts if any(marker in text for marker in markers))
    return {
        "target_ratio": 0.72,
        "observed_ratio": round(marker_hits / max(len(texts), 1), 2),
        "required_markers": markers,
        "minimum_specific_experience_per_post": 2,
    }


def high_performance_guidance(performance_report: dict[str, Any]) -> dict[str, Any]:
    feedback = performance_report.get("writer_engine_feedback", {})
    top = performance_report.get("top_post_analysis", {})
    bottom = performance_report.get("bottom_post_analysis", {})
    return {
        "from_performance_report": {
            "title_keywords": feedback.get("title_generation_rules", {}).get("include_keywords", []),
            "avoid_low_performance_words": feedback.get("title_generation_rules", {}).get(
                "avoid_overused_low_performance_words", []
            ),
            "recommended_article_types": feedback.get("content_rules", {}).get(
                "recommended_article_types", []
            ),
            "target_title_length": feedback.get("title_generation_rules", {}).get(
                "target_length", top.get("average_title_length", 0)
            ),
            "target_content_length": feedback.get("content_rules", {}).get(
                "target_length", top.get("average_content_length", 0)
            ),
        },
        "top_post_common_words": top.get("common_words", []),
        "bottom_post_common_words": bottom.get("common_words", []),
    }


def build_v4_rules(human_review_csv: str | Path, performance_report: dict[str, Any]) -> dict[str, Any]:
    frame = read_human_reviews(human_review_csv)
    texts = review_texts(frame)
    word_counts = Counter()
    for text in texts:
        word_counts.update(tokenize(text))
    experience_examples = extract_experience_examples(texts)
    return {
        "version": "writer_engine_v4",
        "created_at": utc_now(),
        "source": {
            "human_review_csv": str(Path(human_review_csv)),
            "human_review_count": len(frame),
            "performance_report_id": performance_report.get("report_id", ""),
        },
        "goals": {
            "style": "actual_sports_blogger_review",
            "advertising_reduction": True,
            "natural_cons": True,
            "product_adaptive_structure": True,
            "repeat_prevention": True,
            "actual_review_ratio_increase": True,
        },
        "personal_experience_rules": {
            "must_include_specific_metrics": True,
            "metric_examples": [
                "주 3회 러닝",
                "벤치프레스 80kg",
                "하프마라톤 준비",
                "5km 조깅",
                "스쿼트 100kg",
            ],
            "learned_examples": experience_examples,
            "fallback_templates": [
                "최근 {routine_frequency} 정도 {exercise_type}을 하면서 {product_name}을 같이 써봤습니다.",
                "{training_goal}을 준비하면서 {product_name}이 실제 루틴에 맞는지 확인했습니다.",
                "{load_or_distance} 기준으로 운동할 때 {product_name}의 장단점이 꽤 뚜렷했습니다.",
            ],
        },
        "advertising_control_rules": advertising_profile(texts),
        "natural_cons_rules": {
            "required": True,
            "tone": "Acknowledge one limitation without killing trust.",
            "learned_examples": extract_con_examples(texts),
            "templates": [
                "다만 {context}에서는 {con}이 조금 아쉽게 느껴질 수 있습니다.",
                "개인적으로는 {con}이 가장 먼저 보였고, {target_user}라면 확인이 필요합니다.",
                "장점이 분명하지만 {usage_scenario}에서는 {con} 때문에 호불호가 생길 수 있습니다.",
            ],
        },
        "product_structure_rules": product_structure_rules(frame, performance_report),
        "repeat_prevention_rules": {
            "max_same_sentence": 1,
            "max_same_phrase_per_post": 2,
            "avoid_repeated_phrases": repeated_phrases(texts),
            "sentence_variation_required": True,
        },
        "actual_review_ratio_rules": actual_review_ratio(texts),
        "high_performance_rules": high_performance_guidance(performance_report),
        "human_style_dictionary": {
            "common_words": [word for word, _ in word_counts.most_common(30)],
            "preferred_transition_phrases": [
                "개인적으로는",
                "막상 써보면",
                "운동 중에는",
                "처음에는",
                "다만",
                "그래도",
            ],
        },
    }


def write_v4_rules(output_path: str | Path, rules: dict[str, Any]) -> None:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build Writer Engine V4 rules from human reviews and performance data.")
    parser.add_argument("--human-review", required=True, help="Path to human_review.csv")
    parser.add_argument("--performance-report", required=True, help="Path to performance_report.json")
    parser.add_argument("--output", default="writer_v4_rules.json", help="Output rules JSON")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rules = build_v4_rules(args.human_review, load_json(args.performance_report))
    write_v4_rules(args.output, rules)
    print(
        json.dumps(
            {
                "version": rules["version"],
                "human_review_count": rules["source"]["human_review_count"],
                "output": str(Path(args.output).resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

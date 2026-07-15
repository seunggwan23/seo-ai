from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable


TOKEN_PATTERN = re.compile(r"[가-힣A-Za-z0-9]+")
SENTENCE_PATTERN = re.compile(r"[^.!?\n]+[.!?]?")
HEADING_PATTERN = re.compile(r"^#{2,3}\s+(.+)$", re.MULTILINE)
CLICK_PHRASES = {
    "추천",
    "후기",
    "비교",
    "장점",
    "단점",
    "선택",
    "고르는 법",
    "체크포인트",
    "누구에게",
    "몇 가지",
}
OVERSELL_PHRASES = {
    "무조건",
    "강력 추천",
    "구매하세요",
    "지금 구매",
    "최고의",
    "완벽한",
    "역대급",
    "필수템",
    "인생템",
    "품절 대란",
}
AI_STYLE_PHRASES = {
    "살펴보겠습니다",
    "알아보겠습니다",
    "도움이 되셨기를 바랍니다",
    "결론적으로",
    "종합적으로",
    "다양한",
    "효과적인",
    "중요합니다",
    "참고해 주세요",
}
RECOMMENDATION_MARKERS = {
    "추천 대상",
    "이런 분",
    "입문자",
    "준비하는 분",
    "찾는 분",
    "필요한 분",
    "꾸준히 하는 분",
}
PURCHASE_GUIDANCE_MARKERS = {
    "선택 기준",
    "비교",
    "확인",
    "고를 때",
    "판단",
    "추천",
    "살펴볼 만",
}


def load_json(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8-sig") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return data


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in TOKEN_PATTERN.findall(text) if len(token) >= 2]


def without_photo_captions(text: str) -> str:
    return re.sub(r"^\[사진\s+\d+:.+\]$", "", text, flags=re.MULTILINE)


def sentences(text: str) -> list[str]:
    return [
        sentence.strip()
        for sentence in SENTENCE_PATTERN.findall(text)
        if len(sentence.strip()) >= 8
    ]


def clamp(value: float) -> int:
    return max(0, min(100, int(round(value))))


def add_issue(
    issues: list[dict[str, str]],
    category: str,
    severity: str,
    message: str,
    suggestion: str,
) -> None:
    issues.append(
        {
            "category": category,
            "severity": severity,
            "message": message,
            "suggestion": suggestion,
        }
    )


def extract_primary_keyword(
    writer_output: dict[str, Any], product: dict[str, Any] | None = None, keyword: str = ""
) -> str:
    if keyword.strip():
        return keyword.strip()
    if product:
        product_keyword = product.get("keyword") or product.get("primary_keyword")
        if product_keyword:
            return str(product_keyword).strip()
    hashtags = writer_output.get("hashtags", [])
    if hashtags:
        return str(hashtags[0]).lstrip("#").strip()
    return ""


def evaluate_title(
    title: str, keyword: str, rules: dict[str, Any], issues: list[dict[str, str]]
) -> dict[str, Any]:
    title_rules = rules.get("title_generation_rules", {})
    minimum = int(title_rules.get("recommended_min", 15))
    maximum = int(title_rules.get("recommended_max", 35))
    # Small source datasets can yield an overly narrow range. Keep evaluation practical.
    practical_min = max(10, min(minimum, 18))
    practical_max = max(maximum, practical_min + 15, 35)
    keyword_included = bool(keyword and keyword in title)
    length_ok = practical_min <= len(title) <= practical_max
    click_signals = sorted(phrase for phrase in CLICK_PHRASES if phrase in title)
    has_number = bool(re.search(r"\d", title))
    oversell = sorted(phrase for phrase in OVERSELL_PHRASES if phrase in title)

    score = 0
    score += 45 if keyword_included else 0
    score += 25 if length_ok else 10 if 8 <= len(title) <= 45 else 0
    score += min(25, len(click_signals) * 10 + (5 if has_number else 0))
    score += 5 if not oversell else 0

    if not keyword_included:
        add_issue(issues, "title", "high", "제목에 핵심 키워드가 없습니다.", "핵심 키워드를 제목 앞부분에 자연스럽게 넣으세요.")
    if not length_ok:
        add_issue(
            issues,
            "title",
            "medium",
            f"제목 길이가 권장 범위와 다릅니다. 현재 {len(title)}자입니다.",
            f"{practical_min}~{practical_max}자 안에서 핵심 내용을 유지하세요.",
        )
    if not click_signals and not has_number:
        add_issue(issues, "title", "medium", "제목의 클릭 유도 요소가 약합니다.", "후기, 비교, 장단점, 숫자 중 하나를 과장 없이 활용하세요.")
    if oversell:
        add_issue(issues, "title", "high", "제목에 과한 광고 표현이 있습니다.", f"다음 표현을 삭제하거나 완화하세요: {', '.join(oversell)}")
    return {
        "score": clamp(score),
        "keyword_included": keyword_included,
        "length": len(title),
        "recommended_length": {"min": practical_min, "max": practical_max},
        "click_signals": click_signals,
        "contains_number": has_number,
    }


def evaluate_seo(
    content: str, keyword: str, issues: list[dict[str, str]]
) -> dict[str, Any]:
    prose = without_photo_captions(content)
    tokens = tokenize(prose)
    keyword_mentions = prose.count(keyword) if keyword else 0
    density = (keyword_mentions / max(len(tokens), 1)) * 100
    headings = HEADING_PATTERN.findall(content)
    expected_headings = ["개인 경험 도입", "문제 상황", "제품 소개", "장점", "단점", "추천 대상", "마무리"]
    heading_matches = sum(any(expected in heading for heading in headings) for expected in expected_headings)
    length_ok = 1500 <= len(content) <= 2200

    density_score = 35 if 0.8 <= density <= 3.5 else 25 if 0.3 <= density <= 5.0 else 10
    heading_score = round(35 * heading_matches / len(expected_headings))
    length_score = 30 if length_ok else 18 if 1000 <= len(content) <= 2600 else 5
    score = density_score + heading_score + length_score

    if density < 0.8:
        add_issue(issues, "seo", "medium", f"핵심 키워드 밀도가 낮습니다. 현재 {density:.2f}%입니다.", "도입부와 관련 소제목 아래에 키워드를 자연스럽게 보강하세요.")
    if density > 3.5:
        add_issue(issues, "seo", "medium", f"핵심 키워드 밀도가 높습니다. 현재 {density:.2f}%입니다.", "반복되는 키워드를 대명사나 자연스러운 표현으로 바꾸세요.")
    if heading_matches < len(expected_headings):
        missing = [expected for expected in expected_headings if not any(expected in heading for heading in headings)]
        add_issue(issues, "seo", "medium", "필수 소제목 구성이 일부 빠졌습니다.", f"다음 소제목을 확인하세요: {', '.join(missing)}")
    if not length_ok:
        add_issue(issues, "seo", "medium", f"본문 길이가 권장 범위를 벗어났습니다. 현재 {len(content)}자입니다.", "본문을 1500~2200자로 조정하세요.")
    return {
        "score": clamp(score),
        "keyword_mentions": keyword_mentions,
        "keyword_density_percent": round(density, 2),
        "heading_count": len(headings),
        "required_heading_matches": heading_matches,
        "body_length": len(content),
    }


def repeated_sentence_starts(sentence_list: list[str]) -> list[str]:
    starts = [sentence[:12] for sentence in sentence_list if len(sentence) >= 12]
    return [start for start, count in Counter(starts).items() if count >= 2]


def repeated_phrases(tokens: list[str], size: int = 3) -> list[tuple[str, int]]:
    phrases = Counter(" ".join(tokens[index : index + size]) for index in range(len(tokens) - size + 1))
    return [(phrase, count) for phrase, count in phrases.most_common(10) if count >= 3]


def evaluate_naturalness(content: str, issues: list[dict[str, str]]) -> dict[str, Any]:
    prose = without_photo_captions(content)
    sentence_list = sentences(prose)
    tokens = tokenize(prose)
    ai_phrases = sorted(phrase for phrase in AI_STYLE_PHRASES if phrase in prose)
    repeated_starts = repeated_sentence_starts(sentence_list)
    repeats = repeated_phrases(tokens)
    if sentence_list:
        lengths = [len(sentence) for sentence in sentence_list]
        average_length = sum(lengths) / len(lengths)
        uniform_ratio = sum(abs(length - average_length) <= 5 for length in lengths) / len(lengths)
    else:
        average_length = 0
        uniform_ratio = 1

    score = 100
    score -= min(20, len(ai_phrases) * 4)
    score -= min(25, len(repeated_starts) * 8)
    score -= min(30, len(repeats) * 10)
    score -= 12 if len(sentence_list) >= 8 and uniform_ratio >= 0.7 else 0

    if ai_phrases:
        add_issue(issues, "natural", "low", "정형적인 설명 문구가 일부 감지됐습니다.", f"개인적인 관찰로 바꿔 보세요: {', '.join(ai_phrases[:4])}")
    if repeated_starts:
        add_issue(issues, "natural", "medium", "비슷한 문장 시작 표현이 반복됩니다.", f"반복 구간을 다듬으세요: {', '.join(repeated_starts[:3])}")
    if repeats:
        add_issue(issues, "natural", "medium", "같은 표현이 여러 차례 반복됩니다.", f"반복 표현을 줄이세요: {', '.join(phrase for phrase, _ in repeats[:3])}")
    if len(sentence_list) >= 8 and uniform_ratio >= 0.7:
        add_issue(issues, "natural", "low", "문장 길이가 지나치게 균일합니다.", "짧은 경험 문장과 구체적인 설명 문장을 섞어 리듬을 조정하세요.")
    return {
        "score": clamp(score),
        "method": "heuristic",
        "ai_style_phrases": ai_phrases,
        "repeated_sentence_starts": repeated_starts,
        "repeated_phrases": [{"phrase": phrase, "count": count} for phrase, count in repeats],
        "sentence_count": len(sentence_list),
        "average_sentence_length": round(average_length, 1),
    }


def evaluate_conversion(content: str, issues: list[dict[str, str]]) -> dict[str, Any]:
    recommendation_markers = sorted(marker for marker in RECOMMENDATION_MARKERS if marker in content)
    guidance_markers = sorted(marker for marker in PURCHASE_GUIDANCE_MARKERS if marker in content)
    has_pros = "## 장점" in content and len(re.findall(r"^###\s+\d+\.", content, re.MULTILINE)) >= 3
    has_cons = "## 단점" in content
    has_target_section = "## 추천 대상" in content
    target_bullets = len(re.findall(r"^-\s+.+$", content, re.MULTILINE))
    oversell = sorted(phrase for phrase in OVERSELL_PHRASES if phrase in content)

    score = 0
    score += 25 if has_pros else 10
    score += 15 if has_cons else 0
    score += 30 if has_target_section and target_bullets >= 2 else 15 if has_target_section else 0
    score += min(25, len(guidance_markers) * 5)
    score += 5 if not oversell else 0

    if not has_pros:
        add_issue(issues, "conversion", "medium", "장점 3개가 명확히 구분되지 않습니다.", "실사용 장점을 세 가지로 나누어 적으세요.")
    if not has_cons:
        add_issue(issues, "conversion", "medium", "아쉬운 점이 없습니다.", "신뢰도를 위해 실제 사용 중 확인한 단점 한 가지를 포함하세요.")
    if not has_target_section or target_bullets < 2:
        add_issue(issues, "conversion", "high", "추천 대상이 충분히 구체적이지 않습니다.", "추천 대상을 두 가지 이상 구체적인 상황으로 나누어 적으세요.")
    if len(guidance_markers) < 2:
        add_issue(issues, "conversion", "medium", "구매 판단에 도움이 되는 기준이 부족합니다.", "사용 환경, 빈도, 비교 기준을 자연스럽게 추가하세요.")
    if oversell:
        add_issue(issues, "conversion", "high", "과한 구매 유도 문구가 있습니다.", f"신뢰도를 위해 다음 표현을 완화하세요: {', '.join(oversell)}")
    return {
        "score": clamp(score),
        "has_three_pros": has_pros,
        "has_cons": has_cons,
        "has_target_section": has_target_section,
        "target_bullet_count": target_bullets,
        "recommendation_markers": recommendation_markers,
        "purchase_guidance_markers": guidance_markers,
    }


def validate(
    writer_output: dict[str, Any],
    rules: dict[str, Any] | None = None,
    product: dict[str, Any] | None = None,
    keyword: str = "",
    selected_title: str = "",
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
    title_result = evaluate_title(title, primary_keyword, rules, issues)
    seo_result = evaluate_seo(content, primary_keyword, issues)
    natural_result = evaluate_naturalness(content, issues)
    conversion_result = evaluate_conversion(content, issues)
    return {
        "title_score": title_result["score"],
        "seo_score": seo_result["score"],
        "natural_score": natural_result["score"],
        "conversion_score": conversion_result["score"],
        "issues": issues,
        "details": {
            "keyword": primary_keyword,
            "selected_title": title,
            "title": title_result,
            "seo": seo_result,
            "natural": natural_result,
            "conversion": conversion_result,
        },
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate Writer Engine blog draft quality.")
    parser.add_argument("--input", required=True, help="Path to Writer Engine output JSON")
    parser.add_argument("--rules", help="Path to blog_rules.json")
    parser.add_argument("--product", help="Path to product JSON")
    parser.add_argument("--keyword", default="", help="Override primary SEO keyword")
    parser.add_argument("--title", default="", help="Override selected title")
    parser.add_argument("--output", default="validation_result.json", help="Validation JSON output path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rules = load_json(args.rules) if args.rules else {}
    product = load_json(args.product) if args.product else None
    result = validate(
        load_json(args.input),
        rules=rules,
        product=product,
        keyword=args.keyword,
        selected_title=args.title,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Iterable


PROMOTIONAL_PHRASES = {
    "강력 추천",
    "구매하세요",
    "무조건",
    "완벽한",
    "최고의",
    "역대급",
    "필수템",
    "인생템",
    "가성비 갑",
    "품절 대란",
    "지금 구매",
}
TOKEN_PATTERN = re.compile(r"[가-힣A-Za-z0-9]+")
BODY_MIN_LENGTH = 1500
BODY_MAX_LENGTH = 2200
MIN_PHOTO_CAPTIONS = 8


def load_json(path: str | Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8-sig") as file:
        data = json.load(file)
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return data


def as_text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip() or default


def as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [as_text(item) for item in value if as_text(item)]
    if isinstance(value, str):
        return [item.strip() for item in re.split(r"[,|#]", value) if item.strip()]
    return []


def unique(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result = []
    for item in items:
        cleaned = item.strip()
        if cleaned and cleaned not in seen:
            result.append(cleaned)
            seen.add(cleaned)
    return result


def sanitize(text: str) -> str:
    cleaned = text
    for phrase in PROMOTIONAL_PHRASES:
        cleaned = cleaned.replace(phrase, "")
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def sentence(value: str) -> str:
    value = sanitize(as_text(value))
    if not value:
        return ""
    return value if value.endswith((".", "!", "?", "다", "요")) else f"{value}."


def with_particle(word: str, consonant_particle: str, vowel_particle: str) -> str:
    hangul = re.findall(r"[가-힣]", word)
    last = hangul[-1] if hangul else (word[-1] if word else "")
    if "가" <= last <= "힣":
        has_batchim = (ord(last) - ord("가")) % 28 != 0
        return word + (consonant_particle if has_batchim else vowel_particle)
    return word + f"({consonant_particle}/{vowel_particle})"


def normalize_product(data: dict[str, Any]) -> dict[str, Any]:
    name = as_text(data.get("name") or data.get("product_name"))
    if not name:
        raise ValueError("Product JSON requires 'name' or 'product_name'.")
    category = as_text(data.get("category"), "운동용품")
    keyword = as_text(data.get("keyword") or data.get("primary_keyword"), name)
    features = as_list(data.get("features"))
    pros = as_list(data.get("pros") or data.get("advantages"))
    cons = as_list(data.get("cons") or data.get("disadvantages"))
    targets = as_list(data.get("recommended_for") or data.get("targets"))
    photo_captions = as_list(data.get("photo_captions"))
    return {
        "name": sanitize(name),
        "category": sanitize(category),
        "keyword": sanitize(keyword),
        "brand": sanitize(as_text(data.get("brand"))),
        "experience": sanitize(
            as_text(
                data.get("personal_experience") or data.get("experience"),
                f"최근 운동 루틴을 정리하면서 {keyword} 사용감을 직접 확인해 보았습니다.",
            )
        ),
        "problem": sanitize(
            as_text(
                data.get("problem") or data.get("problem_situation"),
                f"운동 중 불편함을 줄이려면 나에게 맞는 {with_particle(category, '을', '를')} 고르는 기준이 필요했습니다.",
            )
        ),
        "usage": sanitize(
            as_text(
                data.get("usage") or data.get("usage_context"),
                "평소 운동 루틴에 넣어 사용감과 관리 편의성을 살펴보았습니다.",
            )
        ),
        "features": features or ["사용 목적에 맞춘 기본 구성", "운동 중 사용하기 쉬운 형태"],
        "pros": (pros + features + ["운동 루틴에 맞춰 활용하기 편했습니다."])[:3],
        "cons": cons or ["사용 목적과 체형에 따라 만족도가 달라질 수 있습니다."],
        "targets": targets or [f"{category} 선택 기준이 필요한 분", "운동 루틴을 꾸준히 관리하는 분"],
        "photo_captions": photo_captions,
        "hashtags": as_list(data.get("hashtags")),
    }


def build_photo_captions(product: dict[str, Any]) -> list[str]:
    defaults = [
        f"{product['name']} 전체 구성 확인",
        f"{product['name']} 주요 부분 가까이 보기",
        f"{product['name']} 크기와 형태 확인",
        f"{product['name']} 운동 전 준비 모습",
        f"{product['name']} 실제 사용 모습",
        f"{product['name']} 사용 중 확인한 포인트",
        f"{product['name']} 사용 후 정리 모습",
        f"{product['name']} 보관 방법 확인",
    ]
    return unique(product["photo_captions"] + defaults)[:MIN_PHOTO_CAPTIONS]


def make_titles(product: dict[str, Any], rules: dict[str, Any]) -> list[str]:
    keyword = product["keyword"]
    category = product["category"]
    name = product["name"]
    feature = product["features"][0]
    templates = [
        f"{keyword} 추천 후기, 직접 써본 {name}",
        f"[{category}] {name} 사용 후기와 체크포인트",
        f"{keyword} 고르는 법, 사용 후 확인한 3가지",
        f"{name} 후기, 운동할 때 살펴본 장단점",
        f"{keyword} 비교 전 알아둘 {name} 특징 3가지",
        f"{category} 추천, {name} 사용감과 아쉬운 점",
        f"{name} 직접 사용 후기, 누구에게 맞을까?",
        f"{keyword} 입문자를 위한 {name} 선택 기준",
        f"[사용 후기] {name} 장점 3가지와 단점",
        f"{keyword} 후기, {feature} 중심으로 살펴보기",
    ]
    title_rules = rules.get("title_generation_rules", {})
    minimum = int(title_rules.get("recommended_min", 10))
    maximum = int(title_rules.get("recommended_max", 40))
    maximum = max(maximum, minimum + 10, 40)
    titles = []
    for title in templates:
        title = sanitize(title)
        if len(title) > maximum:
            title = title[:maximum].rstrip(" ,")
        titles.append(title)
    return unique(titles)[:10]


def build_content(product: dict[str, Any]) -> str:
    pros = product["pros"][:3]
    con = product["cons"][0]
    targets = product["targets"]
    captions = build_photo_captions(product)
    feature_text = ", ".join(product["features"][:4])
    brand_line = f"{product['brand']}의 " if product["brand"] else ""
    name_object = with_particle(product["name"], "을", "를")
    name_topic = with_particle(product["name"], "은", "는")
    category_item = (
        product["category"]
        if product["category"].endswith(("용품", "화", "벨트", "조끼", "매트", "밴드"))
        else f"{product['category']}용품"
    )
    category_object = with_particle(category_item, "을", "를")
    lines = [
        "## 개인 경험 도입",
        sentence(product["experience"]),
        (
            f"처음부터 큰 차이를 기대하기보다는 평소 하던 운동 흐름에서 "
            f"{name_object} 사용해 보고 어떤 부분이 편한지 차근차근 살펴봤습니다."
        ),
        "",
        "## 문제 상황",
        sentence(product["problem"]),
        (
            f"운동용품은 기능이 많아 보여도 실제로 자주 쓰지 않으면 의미가 적습니다. "
            f"그래서 사용 준비가 번거롭지 않은지, 운동 도중 거슬리는 부분은 없는지, "
            f"사용 후 정리는 쉬운지를 중심으로 확인했습니다."
        ),
        "",
        "## 제품 소개",
        (
            f"{name_topic} {brand_line}{product['category']} 카테고리의 운동용품입니다. "
            f"눈에 띈 구성은 {feature_text}입니다. {sentence(product['usage'])}"
        ),
        (
            f"스펙만 나열하기보다 실제 루틴 안에서 언제 손이 가는지를 살펴봤습니다. "
            f"운동 강도와 사용 목적에 따라 느낌은 달라질 수 있으므로 아래 내용도 선택 기준으로 참고해 주세요."
        ),
        "",
    ]
    for index, caption in enumerate(captions, start=1):
        lines.append(f"[사진 {index}: {caption}]")
    lines.extend(["", "## 장점 3개"])
    detail_suffixes = [
        "운동을 시작하기 전에 준비 시간이 길어지지 않아 루틴을 이어 가기 수월했습니다.",
        "몇 차례 반복해서 사용해 보니 어떤 상황에서 활용할지 판단하기 쉬웠습니다.",
        "사용 후 정리까지 고려했을 때 일상 운동에 넣기 부담스럽지 않았습니다.",
    ]
    for index, pro in enumerate(pros, start=1):
        lines.extend(
            [
                f"### {index}. {sanitize(pro)}",
                detail_suffixes[index - 1],
            ]
        )
    lines.extend(
        [
            "",
            "## 단점 1개",
            f"### 1. {sanitize(con)}",
            (
                f"모든 사람에게 같은 느낌을 주는 제품은 아닙니다. "
                f"{category_object} 처음 고른다면 운동 목적과 사용 환경을 먼저 확인하는 편이 좋습니다."
            ),
            "",
            "## 추천 대상",
            f"{name_topic} 다음과 같은 분들이 살펴볼 만합니다.",
        ]
    )
    lines.extend(f"- {sanitize(target)}" for target in targets)
    lines.extend(
        [
            "",
            "## 마무리",
            (
                f"{name_object} 사용하면서 가장 중요하게 본 것은 실제 운동 루틴에 자연스럽게 들어오는지였습니다. "
                f"장점만 보고 결정하기보다는 앞서 적은 아쉬운 점과 자신의 운동 목적을 함께 비교해 보세요."
            ),
            (
                f"저처럼 {product['category']} 선택 기준을 정리하고 싶은 분이라면 "
                f"사용 빈도와 보관 환경까지 생각한 뒤 판단하는 것이 좋겠습니다."
            ),
        ]
    )
    content = "\n".join(lines)
    return fit_body_length(content, product)


def fit_body_length(content: str, product: dict[str, Any]) -> str:
    name_object = with_particle(product["name"], "을", "를")
    category_item = (
        product["category"] if product["category"].endswith("용품") else f"{product['category']}용품"
    )
    additions = [
        (
            "\n\n## 사용 전 체크포인트\n"
            f"{name_object} 고를 때는 운동 장소, 일주일 사용 횟수, 보관 공간을 함께 확인해 보세요. "
            "짧게라도 자주 사용할 계획이라면 준비와 정리 과정이 단순한지가 중요합니다."
        ),
        (
            "\n\n## 사용하면서 확인한 부분\n"
            "한 번의 인상만으로 판단하지 않고 평소 운동 흐름에 여러 차례 넣어 보는 편이 좋았습니다. "
            "처음에는 익숙하지 않은 부분이 있어도 사용 순서를 정하면 필요한 순간을 구분하기 쉬워집니다."
        ),
        (
            "\n\n## 선택 기준 정리\n"
            f"{with_particle(category_item, '을', '를')} 비교할 때는 눈에 띄는 문구보다 내 운동 목적에 맞는지 먼저 보는 편이 좋습니다. "
            "사용 환경과 관리 방법까지 확인하면 구매 후 방치할 가능성을 줄일 수 있습니다."
        ),
    ]
    for addition in additions:
        if len(content) >= BODY_MIN_LENGTH:
            break
        content += addition
    if len(content) > BODY_MAX_LENGTH:
        content = content[:BODY_MAX_LENGTH].rstrip()
    return content


def make_hashtags(product: dict[str, Any], rules: dict[str, Any]) -> list[str]:
    rule_keywords = rules.get("seo_rules", {}).get("priority_keywords", [])
    product_text = " ".join(
        [product["keyword"], product["name"], product["category"], *product["features"]]
    )
    general_keywords = {"비교", "추천", "후기", "사용"}
    related_rule_keywords = [
        keyword
        for keyword in rule_keywords
        if keyword in product_text
        or product["category"] in keyword
        or keyword in general_keywords
    ]
    tags = [
        product["keyword"],
        product["name"],
        product["category"],
        f"{product['category']}추천",
        f"{product['name']}후기",
        *product["hashtags"],
        *related_rule_keywords[:3],
    ]
    return ["#" + re.sub(r"\s+", "", tag) for tag in unique(tags) if tag][:12]


def keyword_count(text: str, keywords: Iterable[str]) -> int:
    return sum(text.count(keyword) for keyword in unique(keywords) if keyword)


def calculate_seo_score(
    titles: list[str], content: str, hashtags: list[str], product: dict[str, Any], rules: dict[str, Any]
) -> dict[str, Any]:
    rule_keywords = rules.get("seo_rules", {}).get("priority_keywords", [])
    keywords = [product["keyword"], product["name"], *rule_keywords[:3]]
    best_title = titles[0]
    checks = {
        "title_keyword": (product["keyword"] in best_title or product["name"] in best_title, 15),
        "title_candidates": (len(titles) == 10, 10),
        "body_length": (BODY_MIN_LENGTH <= len(content) <= BODY_MAX_LENGTH, 20),
        "required_sections": (
            all(
                section in content
                for section in [
                    "## 개인 경험 도입",
                    "## 문제 상황",
                    "## 제품 소개",
                    "## 장점 3개",
                    "## 단점 1개",
                    "## 추천 대상",
                    "## 마무리",
                ]
            ),
            20,
        ),
        "photo_captions": (content.count("[사진 ") >= MIN_PHOTO_CAPTIONS, 10),
        "hashtags": (5 <= len(hashtags) <= 12, 10),
        "keyword_usage": (keyword_count(content, keywords) >= 4, 10),
        "no_excessive_ad_copy": (
            not any(phrase in content or phrase in best_title for phrase in PROMOTIONAL_PHRASES),
            5,
        ),
    }
    breakdown = {name: weight if passed else 0 for name, (passed, weight) in checks.items()}
    score = sum(breakdown.values())
    return {
        "score": score,
        "grade": "A" if score >= 90 else "B" if score >= 75 else "C",
        "breakdown": breakdown,
        "body_length": len(content),
        "keyword_mentions": keyword_count(content, keywords),
    }


def generate(rules: dict[str, Any], product_data: dict[str, Any]) -> dict[str, Any]:
    product = normalize_product(product_data)
    titles = make_titles(product, rules)
    content = build_content(product)
    hashtags = make_hashtags(product, rules)
    return {
        "title_candidates": titles,
        "content": content,
        "hashtags": hashtags,
        "seo_score": calculate_seo_score(titles, content, hashtags, product, rules),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a sports product review draft from analyzed blog writing rules."
    )
    parser.add_argument("--rules", required=True, help="Path to blog_rules.json")
    parser.add_argument("--product", required=True, help="Path to product JSON")
    parser.add_argument("--output", default="writer_output.json", help="Generated JSON output path")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = generate(load_json(args.rules), load_json(args.product))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    print(json.dumps({"output": str(output.resolve()), "seo_score": result["seo_score"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

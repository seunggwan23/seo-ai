from __future__ import annotations

import argparse
import json
import re
import sqlite3
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pandas as pd


TOKEN_PATTERN = re.compile(r"[가-힣A-Za-z0-9]+")
DEFAULT_STOPWORDS = {
    "그리고",
    "하지만",
    "있는",
    "없는",
    "합니다",
    "입니다",
    "오늘",
    "이번",
    "정말",
    "사용",
    "제품",
    "운동",
    "대한",
    "위한",
    "하면",
    "에서",
    "으로",
    "으로도",
    "이런",
    "저는",
    "제가",
    "그냥",
    "좋은",
    "the",
    "and",
    "for",
    "with",
}


def load_json(path: str | Path) -> Any:
    with Path(path).open("r", encoding="utf-8-sig") as file:
        return json.load(file)


def extract_records(data: Any, preferred_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in preferred_keys:
            value = data.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        if all(not isinstance(value, (list, dict)) for value in data.values()):
            return [{"id": key, "views": value} for key, value in data.items()]
    raise ValueError("JSON must contain a list of records or a supported record collection.")


def first_value(record: dict[str, Any], keys: Iterable[str], default: Any = "") -> Any:
    for key in keys:
        value = record.get(key)
        if value is not None:
            return value
    return default


def normalize_keywords(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [
            item.strip().lstrip("#")
            for item in re.split(r"[,|#]", value)
            if item.strip().lstrip("#")
        ]
    return []


def tokenize(text: Any, stopwords: set[str] | None = None) -> list[str]:
    stopwords = DEFAULT_STOPWORDS if stopwords is None else stopwords
    return [
        token.lower()
        for token in TOKEN_PATTERN.findall(str(text))
        if len(token) >= 2 and token.lower() not in stopwords
    ]


def normalize_posts(post_records: list[dict[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for index, record in enumerate(post_records, start=1):
        post_id = str(first_value(record, ("id", "post_id", "logNo", "url"), index))
        title = str(first_value(record, ("title", "subject", "name"), ""))
        content = str(first_value(record, ("content", "body", "text", "description"), ""))
        category = str(first_value(record, ("category", "category_name", "topic"), "미분류"))
        keywords = normalize_keywords(first_value(record, ("keywords", "tags", "hashtags"), []))
        inline_views = first_value(record, ("views", "view_count", "hits", "조회수"), 0)
        rows.append(
            {
                "post_id": post_id,
                "title": title,
                "content": content,
                "category": category or "미분류",
                "keywords": keywords,
                "published_at": str(
                    first_value(record, ("published_at", "created_at", "date"), "")
                ),
                "views": pd.to_numeric(inline_views, errors="coerce"),
            }
        )
    return pd.DataFrame(rows)


def load_views(path: str | Path | None) -> pd.DataFrame:
    if not path:
        return pd.DataFrame(columns=["post_id", "views"])
    path = Path(path)
    if path.suffix.lower() == ".csv":
        records = pd.read_csv(path).to_dict(orient="records")
    else:
        records = extract_records(load_json(path), ("views", "data", "posts", "items"))
    rows = []
    for record in records:
        post_id = str(first_value(record, ("post_id", "id", "logNo", "url"), ""))
        views = pd.to_numeric(
            first_value(record, ("views", "view_count", "hits", "조회수"), 0),
            errors="coerce",
        )
        if post_id:
            rows.append({"post_id": post_id, "views_external": views})
    return pd.DataFrame(rows)


def prepare_dataframe(posts_path: str | Path, views_path: str | Path | None) -> pd.DataFrame:
    post_records = extract_records(load_json(posts_path), ("posts", "data", "items", "results"))
    if not post_records:
        raise ValueError("No blog posts were found in the input JSON.")
    posts = normalize_posts(post_records)
    views = load_views(views_path)
    if not views.empty:
        views = views.groupby("post_id", as_index=False)["views_external"].max()
        posts = posts.merge(views, how="left", on="post_id")
        posts["views"] = posts["views_external"].fillna(posts["views"])
        posts = posts.drop(columns=["views_external"])
    posts["views"] = posts["views"].fillna(0).astype(int)
    posts["title_length"] = posts["title"].str.len()
    posts["body_length"] = posts["content"].str.len()
    posts["title_tokens"] = posts["title"].map(tokenize)
    posts["body_tokens"] = posts["content"].map(tokenize)
    posts["all_tokens"] = posts.apply(
        lambda row: row["title_tokens"] + row["body_tokens"] + row["keywords"], axis=1
    )
    posts["keyword_count"] = posts["keywords"].map(len)
    posts["has_number_in_title"] = posts["title"].str.contains(r"\d", regex=True)
    posts["has_brackets_in_title"] = posts["title"].str.contains(r"[\[\(\{【]", regex=True)
    posts["has_question_in_title"] = posts["title"].str.contains(r"\?", regex=True)
    if posts.empty:
        raise ValueError("No blog posts were found in the input JSON.")
    return posts


def rounded(value: Any, digits: int = 1) -> float:
    return round(float(value), digits)


def numeric_summary(series: pd.Series) -> dict[str, float]:
    return {
        "min": rounded(series.min(), 0),
        "median": rounded(series.median(), 1),
        "mean": rounded(series.mean(), 1),
        "max": rounded(series.max(), 0),
    }


def preferred_range(series: pd.Series) -> dict[str, int]:
    return {
        "recommended_min": int(round(series.quantile(0.25))),
        "recommended_max": int(round(series.quantile(0.75))),
    }


def token_counter(token_lists: Iterable[list[str]]) -> Counter[str]:
    counter: Counter[str] = Counter()
    for tokens in token_lists:
        counter.update(tokens)
    return counter


def top_tokens(counter: Counter[str], limit: int = 20) -> list[dict[str, Any]]:
    return [{"word": word, "count": count} for word, count in counter.most_common(limit)]


def token_opportunities(posts: pd.DataFrame, top_posts: pd.DataFrame, limit: int = 15) -> list[dict[str, Any]]:
    all_counter = token_counter(posts["all_tokens"])
    top_counter = token_counter(top_posts["all_tokens"])
    all_total = max(sum(all_counter.values()), 1)
    top_total = max(sum(top_counter.values()), 1)
    rows = []
    for word, top_count in top_counter.items():
        if top_count < 2 and len(top_posts) >= 4:
            continue
        all_rate = all_counter[word] / all_total
        top_rate = top_count / top_total
        rows.append(
            {
                "word": word,
                "top_post_count": top_count,
                "all_post_count": all_counter[word],
                "lift": rounded(top_rate / max(all_rate, 1e-9), 2),
            }
        )
    return sorted(rows, key=lambda row: (row["lift"], row["top_post_count"]), reverse=True)[:limit]


def category_performance(posts: pd.DataFrame) -> list[dict[str, Any]]:
    grouped = (
        posts.groupby("category", dropna=False)["views"]
        .agg(post_count="count", total_views="sum", average_views="mean", median_views="median")
        .reset_index()
        .sort_values(["average_views", "post_count"], ascending=[False, False])
    )
    grouped["average_views"] = grouped["average_views"].round(1)
    grouped["median_views"] = grouped["median_views"].round(1)
    return grouped.to_dict(orient="records")


def boolean_rate(posts: pd.DataFrame, column: str) -> float:
    return rounded(posts[column].mean() * 100, 1)


def analyze(posts: pd.DataFrame, top_ratio: float = 0.25) -> dict[str, Any]:
    top_count = max(1, int(round(len(posts) * top_ratio)))
    top_posts = posts.nlargest(top_count, "views").copy()
    all_words = token_counter(posts["all_tokens"])
    title_words = token_counter(posts["title_tokens"])
    body_words = token_counter(posts["body_tokens"])
    opportunities = token_opportunities(posts, top_posts)
    categories = category_performance(posts)
    top_categories = categories[:3]
    top_keywords = [item["word"] for item in opportunities[:10]]

    title_range = preferred_range(top_posts["title_length"])
    body_range = preferred_range(top_posts["body_length"])
    keyword_range = preferred_range(top_posts["keyword_count"])
    top_post_features = {
        "sample_size": len(top_posts),
        "selection": f"top {rounded(top_ratio * 100, 0):.0f}% by views",
        "average_views": rounded(top_posts["views"].mean(), 1),
        "title_length": numeric_summary(top_posts["title_length"]),
        "body_length": numeric_summary(top_posts["body_length"]),
        "keyword_count": numeric_summary(top_posts["keyword_count"]),
        "title_pattern_rates_percent": {
            "contains_number": boolean_rate(top_posts, "has_number_in_title"),
            "contains_brackets": boolean_rate(top_posts, "has_brackets_in_title"),
            "contains_question_mark": boolean_rate(top_posts, "has_question_in_title"),
        },
        "high_performance_keywords": opportunities,
    }
    blog_writing_rules = {
        "title_length": title_range,
        "body_length": body_range,
        "keyword_count": keyword_range,
        "recommended_categories": [
            {
                "category": row["category"],
                "average_views": row["average_views"],
                "post_count": row["post_count"],
            }
            for row in top_categories
        ],
        "frequent_words": top_tokens(all_words),
        "top_post_features": top_post_features,
    }
    seo_rules = {
        "priority_keywords": top_keywords,
        "keyword_usage": [
            "우선 키워드 한두 개를 제목에 자연스럽게 포함합니다.",
            "우선 키워드를 도입부와 관련 본문 구간에 배치합니다.",
            "기계적인 키워드 반복을 피하고 읽기 쉬운 문장을 유지합니다.",
        ],
        "category_strategy": "평균 조회수가 높고 글 이력이 충분한 카테고리를 우선합니다.",
        "measurement": "새 조회수 데이터를 추가한 뒤 다시 분석하여 규칙을 갱신합니다.",
    }
    title_generation_rules = {
        **title_range,
        "recommended_keywords": top_keywords,
        "patterns_to_test": {
            "number": top_post_features["title_pattern_rates_percent"]["contains_number"],
            "brackets": top_post_features["title_pattern_rates_percent"]["contains_brackets"],
            "question": top_post_features["title_pattern_rates_percent"]["contains_question_mark"],
        },
        "templates": [
            "{keyword} 추천: {benefit} 중심으로 고르는 법",
            "[{category}] {keyword} 사용 후기와 체크포인트",
            "{keyword} {number}가지 비교, 내 운동에 맞는 선택은?",
        ],
    }
    return {
        "metadata": {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "post_count": len(posts),
            "total_views": int(posts["views"].sum()),
            "top_post_count": len(top_posts),
        },
        "blog_writing_rules": blog_writing_rules,
        "seo_rules": seo_rules,
        "title_generation_rules": title_generation_rules,
        "analysis_details": {
            "overall_title_length": numeric_summary(posts["title_length"]),
            "overall_body_length": numeric_summary(posts["body_length"]),
            "category_performance": categories,
            "frequent_title_words": top_tokens(title_words),
            "frequent_body_words": top_tokens(body_words),
            "top_posts": top_posts[
                ["post_id", "title", "category", "views", "title_length", "body_length"]
            ].to_dict(orient="records"),
        },
    }


def initialize_database(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS analysis_runs (
            run_id TEXT PRIMARY KEY,
            generated_at TEXT NOT NULL,
            post_count INTEGER NOT NULL,
            total_views INTEGER NOT NULL,
            top_post_count INTEGER NOT NULL,
            rules_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS posts (
            run_id TEXT NOT NULL,
            post_id TEXT NOT NULL,
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            published_at TEXT,
            views INTEGER NOT NULL,
            title_length INTEGER NOT NULL,
            body_length INTEGER NOT NULL,
            keyword_count INTEGER NOT NULL,
            PRIMARY KEY (run_id, post_id),
            FOREIGN KEY (run_id) REFERENCES analysis_runs(run_id)
        );

        CREATE TABLE IF NOT EXISTS category_performance (
            run_id TEXT NOT NULL,
            category TEXT NOT NULL,
            post_count INTEGER NOT NULL,
            total_views INTEGER NOT NULL,
            average_views REAL NOT NULL,
            median_views REAL NOT NULL,
            PRIMARY KEY (run_id, category),
            FOREIGN KEY (run_id) REFERENCES analysis_runs(run_id)
        );

        CREATE TABLE IF NOT EXISTS word_frequency (
            run_id TEXT NOT NULL,
            source TEXT NOT NULL,
            word TEXT NOT NULL,
            frequency INTEGER NOT NULL,
            PRIMARY KEY (run_id, source, word),
            FOREIGN KEY (run_id) REFERENCES analysis_runs(run_id)
        );

        CREATE TABLE IF NOT EXISTS top_post_features (
            run_id TEXT NOT NULL,
            feature_name TEXT NOT NULL,
            feature_json TEXT NOT NULL,
            PRIMARY KEY (run_id, feature_name),
            FOREIGN KEY (run_id) REFERENCES analysis_runs(run_id)
        );
        """
    )


def save_analysis(db_path: str | Path, posts: pd.DataFrame, rules: dict[str, Any]) -> str:
    run_id = str(uuid.uuid4())
    metadata = rules["metadata"]
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as connection:
        with connection:
            initialize_database(connection)
            connection.execute(
                "INSERT INTO analysis_runs VALUES (?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    metadata["generated_at"],
                    metadata["post_count"],
                    metadata["total_views"],
                    metadata["top_post_count"],
                    json.dumps(rules, ensure_ascii=False),
                ),
            )
            post_rows = [
                (
                    run_id,
                    row.post_id,
                    row.title,
                    row.category,
                    row.published_at,
                    int(row.views),
                    int(row.title_length),
                    int(row.body_length),
                    int(row.keyword_count),
                )
                for row in posts.itertuples()
            ]
            connection.executemany("INSERT INTO posts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", post_rows)
            category_rows = [
                (
                    run_id,
                    row["category"],
                    row["post_count"],
                    row["total_views"],
                    row["average_views"],
                    row["median_views"],
                )
                for row in rules["analysis_details"]["category_performance"]
            ]
            connection.executemany(
                "INSERT INTO category_performance VALUES (?, ?, ?, ?, ?, ?)", category_rows
            )
            for source, column in (("title", "title_tokens"), ("body", "body_tokens"), ("all", "all_tokens")):
                frequency_rows = [
                    (run_id, source, word, frequency)
                    for word, frequency in token_counter(posts[column]).items()
                ]
                connection.executemany("INSERT INTO word_frequency VALUES (?, ?, ?, ?)", frequency_rows)
            feature_rows = [
                (run_id, name, json.dumps(value, ensure_ascii=False))
                for name, value in rules["blog_writing_rules"]["top_post_features"].items()
            ]
            connection.executemany("INSERT INTO top_post_features VALUES (?, ?, ?)", feature_rows)
    return run_id


def write_rules(path: str | Path, rules: dict[str, Any], run_id: str) -> None:
    output = {"run_id": run_id, **rules}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, indent=2)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyze blog posts and extract high-view SEO writing patterns."
    )
    parser.add_argument("--posts", required=True, help="Path to blog post JSON file")
    parser.add_argument("--views", help="Path to view count JSON or CSV file")
    parser.add_argument("--db", default="blog_analysis.db", help="SQLite output path")
    parser.add_argument("--output", default="blog_rules.json", help="Generated rules JSON path")
    parser.add_argument(
        "--top-ratio",
        type=float,
        default=0.25,
        help="High-performance post ratio used for pattern extraction (default: 0.25)",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not 0 < args.top_ratio <= 1:
        raise ValueError("--top-ratio must be greater than 0 and less than or equal to 1.")
    posts = prepare_dataframe(args.posts, args.views)
    rules = analyze(posts, args.top_ratio)
    run_id = save_analysis(args.db, posts, rules)
    write_rules(args.output, rules, run_id)
    print(
        json.dumps(
            {
                "run_id": run_id,
                "posts_analyzed": len(posts),
                "database": str(Path(args.db).resolve()),
                "rules": str(Path(args.output).resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

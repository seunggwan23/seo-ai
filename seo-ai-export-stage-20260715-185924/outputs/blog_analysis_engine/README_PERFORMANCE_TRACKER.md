# Performance Tracker

발행된 블로그 글의 성과를 SQLite에 저장하고, 상위/하위 글 분석과 Writer Engine 개선 피드백,
AI 재학습 데이터를 생성합니다.

## 입력 데이터

`posts`, `data`, `items`, `results`, `performance` 중 하나의 배열을 가진 JSON 또는 배열 JSON을 지원합니다.

지원 필드:

- `post_id`, `id`, `logNo`, `url`
- `pipeline_run_id`, `run_id`
- `campaign_id`
- `title`, `subject`, `name`
- `post_url`, `url`, `link`
- `views`, `view_count`, `hits`, `조회수`
- `likes`, `like_count`, `sympathy`, `공감`
- `comments`, `comment_count`, `댓글`
- `published_at`, `published_date`, `date`

예시:

```json
{
  "posts": [
    {
      "post_id": "post-001",
      "pipeline_run_id": "generated-post-run-id",
      "title": "홈트 밴드 실사용 후기",
      "views": 1840,
      "likes": 42,
      "comments": 11,
      "published_at": "2026-06-01"
    }
  ]
}
```

## 실행

```powershell
python performance_tracker.py `
  --metrics sample_data/performance_metrics.json `
  --db result/blog_analysis.db `
  --output result/performance_report.json
```

## 출력

`performance_report.json`에는 다음 항목이 포함됩니다.

- `summary`: 전체 조회수, 공감, 댓글, 평균 성과 점수
- `top_posts`: 성과 상위 글
- `bottom_posts`: 성과 하위 글
- `top_post_analysis`: 상위 글 제목 단어, 글 유형, 평균 길이
- `bottom_post_analysis`: 하위 글 제목 단어, 글 유형, 평균 길이
- `writer_engine_feedback`: Writer Engine 개선 규칙
- `ai_retraining_data`: 재학습용 고성과/저성과 샘플

## SQLite 테이블

- `published_post_performance`
- `performance_reports`
- `performance_training_data`

## 테스트

```powershell
python -m unittest tests.test_performance_tracker -v
```

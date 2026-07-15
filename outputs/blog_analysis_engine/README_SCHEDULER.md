# Scheduler V1

Collector, Image Analyzer, Writer Engine, Evaluation Engine, SQLite 저장, Dashboard 갱신까지
전체 파이프라인을 정해진 시간에 실행하기 위한 스케줄러입니다.

## 실행 흐름

1. Collector 실행
2. 신규 캠페인 확인
3. Image Analyzer 실행
4. Writer Engine 실행
5. 평가 엔진 실행
6. SQLite 저장
7. Admin Dashboard에서 상태 확인
8. 검수 대기 상태 생성

이미 처리한 `campaign_id`는 `collected_campaigns` 테이블 기준으로 제외합니다.

## 설정

기본 설정 파일은 `sample_data/scheduler_config.json`입니다.

```json
{
  "schedule": {
    "type": "daily",
    "time": "09:00"
  },
  "connector_config": "sample_data/connector_config.json",
  "rules": "result/blog_rules.json",
  "db": "result/blog_analysis.db",
  "output_dir": "result/scheduler",
  "analyze_images": true,
  "max_retries": 3
}
```

지원 스케줄:

- 매일: `{ "type": "daily", "time": "09:00" }`
- 매주: `{ "type": "weekly", "day_of_week": "mon", "time": "09:00" }`
- Cron: `{ "type": "cron", "expression": "0 9 * * *" }`

## 즉시 실행

```powershell
python scheduler.py --config sample_data/scheduler_config.json --run-now
```

출력:

```json
{
  "started_at": "",
  "finished_at": "",
  "new_campaigns": 0,
  "generated_posts": 0,
  "failed": 0
}
```

## Streamlit 수동 실행

Admin Dashboard 상단의 `[지금 실행]` 버튼을 누르면 동일한 스케줄러가 즉시 실행됩니다.

```powershell
streamlit run streamlit_app.py
```

## 실행 로그

SQLite `scheduler_logs` 테이블에 저장됩니다.

```sql
CREATE TABLE scheduler_logs (
  id TEXT PRIMARY KEY,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  status TEXT NOT NULL,
  processed_count INTEGER NOT NULL DEFAULT 0,
  error_message TEXT,
  result_json TEXT
);
```

## 실패 재시도

캠페인별 최대 `max_retries`회 재시도합니다. 기본값은 3회입니다.

## Windows Task Scheduler

등록 명령 출력:

```powershell
python scheduler.py --config sample_data/scheduler_config.json --print-windows-task
```

출력된 `schtasks` 명령을 PowerShell에서 실행하면 됩니다.

## Cron

crontab 라인 출력:

```powershell
python scheduler.py --config sample_data/scheduler_config.json --print-cron
```

출력된 라인을 Linux/macOS의 `crontab -e`에 추가하면 됩니다.

## 테스트

```powershell
python -m unittest tests.test_scheduler -v
```

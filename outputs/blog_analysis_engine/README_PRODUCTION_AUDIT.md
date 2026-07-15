# Production Readiness Audit

현재 블로그 자동화 시스템이 실제 운영 가능한 상태인지 점검하고 `production_report.json`을 생성합니다.

## 검사 항목

1. Collector 정상 동작
2. Image Analyzer 정상 동작
3. Writer Engine 정상 동작
4. Evaluation Engine 정상 동작
5. Scheduler 정상 동작
6. Dashboard 정상 동작
7. Performance Tracker 정상 동작
8. SQLite 무결성 검사
9. 환경변수 검사
10. OpenAI API 연결 검사
11. Playwright 브라우저 검사
12. 네이버 로그인 검사
13. Draft Uploader 검사
14. 폴더 권한 검사
15. 로그 파일 생성 검사

## 실행

```powershell
python production_audit.py `
  --db result/blog_analysis.db `
  --rules result/blog_rules.json `
  --scheduler-config sample_data/scheduler_config.json `
  --output result/production_report.json
```

## 출력

```json
{
  "operational_readiness_score": 86,
  "critical_errors": [],
  "warnings": [],
  "recommendations": [],
  "checks": []
}
```

## Dashboard

Streamlit Admin Dashboard의 `Production Readiness Audit` 영역에서 `[운영 준비 점검 실행]` 버튼을 누르면
동일한 감사가 실행되고 최근 결과가 표시됩니다.

```powershell
streamlit run streamlit_app.py
```

## 외부 연결 검사 정책

기본 감사는 안전한 로컬 검사 중심입니다.

- `OPENAI_API_KEY` 존재 여부 확인
- `NAVER_ID`, `NAVER_PASSWORD` 존재 여부 확인
- Playwright 모듈 로드 확인
- 네이버 실제 로그인은 CAPTCHA/보안 정책 때문에 자동 시도하지 않습니다.

## 테스트

```powershell
python -m unittest tests.test_production_audit -v
```

# Sports Blog Automation Engine

운동용품 블로그 운영을 자동화하는 Python/Streamlit 기반 시스템입니다.

## 주요 기능

- 기존 블로그 글 분석 및 작성 규칙 추출
- 캠페인 Collector
- OpenAI Vision 기반 Image Analyzer
- Writer Engine V1~V4
- SEO/자연스러움/경험/E-E-A-T 평가 엔진
- Auto Pipeline
- Campaign Batch Tester
- Naver Draft Uploader
- Performance Tracker
- Scheduler V1
- Admin Dashboard
- Production Readiness Audit

## 설치

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Node.js 기반 Playwright를 사용하는 Collector/Draft Uploader를 실제 운영하려면 Node.js LTS도 설치하세요.

```powershell
node --version
npm install playwright
```

## 환경변수

```powershell
$env:OPENAI_API_KEY = "your-openai-api-key"
$env:NAVER_ID = "your-naver-id"
$env:NAVER_PASSWORD = "your-naver-password"
```

## Streamlit 실행

```powershell
streamlit run streamlit_app.py
```

접속 주소:

```text
http://localhost:8501
```

## 기본 실행 예시

블로그 분석:

```powershell
python blog_analyzer.py `
  --posts sample_data/posts.json `
  --views sample_data/views.json `
  --db result/blog_analysis.db `
  --output result/blog_rules.json
```

Auto Pipeline:

```powershell
python auto_pipeline.py `
  --product sample_data/pipeline_product.json `
  --rules result/blog_rules.json `
  --db result/blog_analysis.db `
  --output result/generated_post.json
```

Performance Tracker:

```powershell
python performance_tracker.py `
  --metrics sample_data/performance_metrics.json `
  --db result/blog_analysis.db `
  --output result/performance_report.json
```

Scheduler 즉시 실행:

```powershell
python scheduler.py --config sample_data/scheduler_config.json --run-now
```

Production Readiness Audit:

```powershell
python production_audit.py `
  --db result/blog_analysis.db `
  --rules result/blog_rules.json `
  --scheduler-config sample_data/scheduler_config.json `
  --output result/production_report.json
```

## 네이버 블로그 임시저장 테스트

1. `NAVER_ID`, `NAVER_PASSWORD`를 설정합니다.
2. Streamlit을 실행합니다.
3. 글을 생성합니다.
4. 검수 승인 버튼을 누릅니다.
5. 임시저장 버튼을 누릅니다.
6. 브라우저에서 CAPTCHA/2단계 인증이 뜨면 직접 처리합니다.

CLI 실행:

```powershell
python naver_draft_uploader.py `
  --db result/blog_analysis.db `
  --pipeline-run-id "<approved_pipeline_run_id>" `
  --config sample_data/naver_uploader_config.json
```

자동 발행은 지원하지 않으며, 임시저장만 수행합니다.

## 테스트

```powershell
python -m unittest discover -s tests -v
```

## GitHub 배포 주의사항

다음 항목은 커밋하지 않습니다.

- `.env`
- `result/`
- `*.db`
- `__pycache__/`
- 다운로드 이미지
- 로컬 로그

루트 `.gitignore`가 위 항목을 제외합니다.

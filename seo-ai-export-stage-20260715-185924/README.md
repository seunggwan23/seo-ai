# SEO AI Blog Automation

운동용품 블로그 자동화 시스템입니다. 캠페인 수집, 이미지 분석, Writer Engine, 품질 평가, 네이버 블로그 임시저장, 성과 추적, 스케줄러, 운영 대시보드까지 하나의 파이프라인으로 연결합니다.

## Project Location

실행 프로젝트는 아래 폴더에 있습니다.

```text
outputs/blog_analysis_engine/
```

## Quick Start

```powershell
cd outputs/blog_analysis_engine
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
streamlit run streamlit_app.py
```

브라우저에서 `http://localhost:8501`로 접속합니다.

## Environment Variables

`.env.example`를 참고해서 Windows 환경변수를 설정합니다.

```powershell
$env:OPENAI_API_KEY = "your-openai-api-key"
$env:NAVER_ID = "your-naver-id"
$env:NAVER_PASSWORD = "your-naver-password"
```

영구 저장:

```powershell
setx OPENAI_API_KEY "your-openai-api-key"
setx NAVER_ID "your-naver-id"
setx NAVER_PASSWORD "your-naver-password"
```

## GitHub Upload

```powershell
git init
git add .
git commit -m "Initial blog automation system"
git branch -M main
git remote add origin https://github.com/<USER>/<REPOSITORY>.git
git push -u origin main
```

`result/`, `.env`, DB 파일, 캐시 파일은 `.gitignore`로 제외됩니다.

## ZIP Export

PowerShell에서:

```powershell
Compress-Archive `
  -Path outputs\blog_analysis_engine `
  -DestinationPath blog_analysis_engine.zip `
  -Force
```

실행 결과와 DB를 제외한 배포용 ZIP을 만들고 싶다면 GitHub에 올릴 파일만 새 폴더에 복사한 뒤 압축하는 방식을 권장합니다.

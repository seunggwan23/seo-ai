# Naver Draft Uploader V1

검수 화면에서 승인된 글만 네이버 블로그 `임시저장`으로 보냅니다. 자동 발행은 지원하지 않습니다.
Playwright는 기본값으로 `headless=false`를 사용하므로 CAPTCHA나 추가 인증이 뜨면 열린 브라우저에서
수동으로 처리할 수 있습니다.

## 필수 환경변수

```powershell
$env:NAVER_ID = "네이버 아이디"
$env:NAVER_PASSWORD = "네이버 비밀번호"
```

## CLI 실행

```powershell
python naver_draft_uploader.py `
  --db result/blog_analysis.db `
  --pipeline-run-id "검수 승인된 pipeline_run_id" `
  --config sample_data/naver_uploader_config.json
```

## 동작 흐름

1. SQLite `generated_posts`에서 `approved = true`인 글을 조회합니다.
2. 제목, 본문, 로컬 이미지 경로를 Playwright 업로더에 전달합니다.
3. 네이버 로그인 후 블로그 글쓰기 화면으로 이동합니다.
4. 제목과 본문을 입력하고 이미지를 업로드합니다.
5. `임시저장` 버튼만 클릭합니다.
6. 결과를 `draft_posts`에 저장하고 실패는 `draft_upload_logs`에 남깁니다.

## 저장 테이블

```sql
CREATE TABLE draft_posts (
  id TEXT PRIMARY KEY,
  campaign_id TEXT,
  pipeline_run_id TEXT NOT NULL,
  title TEXT NOT NULL,
  draft_id TEXT NOT NULL,
  draft_url TEXT NOT NULL,
  created_at TEXT NOT NULL
);
```

## Streamlit

검수 페이지에서 생성 글 하단의 `[검수 승인]` 버튼을 먼저 누른 뒤 `[임시저장]` 버튼을 실행합니다.
승인되지 않은 글은 임시저장 버튼이 비활성화됩니다.

네이버 에디터 UI가 변경되면 `sample_data/naver_uploader_config.json`의 셀렉터만 조정하면 됩니다.

## 테스트

```powershell
python -m unittest discover -s tests -v
```

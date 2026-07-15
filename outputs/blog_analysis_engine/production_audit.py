from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from admin_dashboard import collect_admin_status
from auto_pipeline import run_pipeline
from blog_connector import campaign_to_product, initialize_connector_database
from image_analyzer import normalize_analysis
from naver_draft_uploader import DEFAULT_CONFIG as NAVER_CONFIG, DEFAULT_NODE, initialize_draft_database
from performance_tracker import run_performance_tracking
from scheduler import initialize_scheduler_database, run_scheduler_once
from validation_engine import load_json
from validation_engine_v2 import validate_v2
from writer_engine_v3 import generate_v3


CHECKS = [
    "collector",
    "image_analyzer",
    "writer_engine",
    "evaluation_engine",
    "scheduler",
    "dashboard",
    "performance_tracker",
    "sqlite_integrity",
    "environment_variables",
    "openai_api",
    "playwright_browser",
    "naver_login",
    "draft_uploader",
    "folder_permissions",
    "log_files",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def check_item(name: str, status: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "status": status,
        "message": message,
        "details": details or {},
    }


def status_score(status: str) -> int:
    return {"pass": 100, "warn": 60, "fail": 0}.get(status, 0)


def file_exists(path: str | Path) -> bool:
    return Path(path).exists()


def writable_dir(path: str | Path) -> bool:
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(dir=path, delete=True) as file:
            file.write(b"ok")
        return True
    except OSError:
        return False


def sqlite_integrity(db_path: str | Path) -> dict[str, Any]:
    if not Path(db_path).exists():
        return check_item("SQLite 무결성 검사", "warn", "SQLite DB가 아직 생성되지 않았습니다.")
    with closing(sqlite3.connect(db_path)) as connection:
        result = connection.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
    status = "pass" if result == "ok" else "fail"
    return check_item(
        "SQLite 무결성 검사",
        status,
        "SQLite integrity_check 통과" if status == "pass" else str(result),
        {"tables": tables},
    )


def check_collector(db_path: str | Path) -> dict[str, Any]:
    sample = {
        "campaign_id": "audit-campaign",
        "title": "감사 테스트 캠페인",
        "description": "가벼운 소재\n러닝용",
        "images": [],
        "link": "https://example.com/audit",
    }
    try:
        product = campaign_to_product(sample)
        with closing(sqlite3.connect(db_path)) as connection:
            initialize_connector_database(connection)
        if product["product_name"]:
            return check_item("Collector 정상 동작", "pass", "캠페인 데이터를 Writer 입력값으로 변환할 수 있습니다.")
        return check_item("Collector 정상 동작", "fail", "캠페인 상품명이 비어 있습니다.")
    except Exception as error:
        return check_item("Collector 정상 동작", "fail", str(error))


def check_image_analyzer() -> dict[str, Any]:
    try:
        normalized = normalize_analysis(
            {
                "product_type": "러닝 조끼",
                "features": ["가벼움"],
                "materials": ["메쉬"],
                "colors": ["검정"],
                "usage_scenarios": ["러닝"],
                "selling_points": ["통기성"],
            }
        )
        return check_item(
            "Image Analyzer 정상 동작",
            "pass" if normalized["features"] else "fail",
            "이미지 분석 결과 스키마를 정규화할 수 있습니다.",
            normalized,
        )
    except Exception as error:
        return check_item("Image Analyzer 정상 동작", "fail", str(error))


def check_writer_engine(rules: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    product = {
        "product_name": "감사 테스트 러닝 밴드",
        "category": "운동용품",
        "features": ["가벼운 소재", "러닝 보조"],
        "personal_experience": "주 3회 러닝 루틴에서 착용감을 확인했습니다.",
    }
    try:
        generated = generate_v3(rules, product)
        ok = bool(generated.get("content")) and len(generated.get("title_candidates", [])) == 10
        return (
            check_item(
                "Writer Engine 정상 동작",
                "pass" if ok else "fail",
                "Writer Engine이 제목 후보와 본문을 생성했습니다." if ok else "Writer 출력이 불완전합니다.",
                {"article_type": generated.get("article_type", "")},
            ),
            generated,
        )
    except Exception as error:
        return check_item("Writer Engine 정상 동작", "fail", str(error)), None


def check_evaluation_engine(
    generated: dict[str, Any] | None,
    rules: dict[str, Any],
    db_path: str | Path,
) -> dict[str, Any]:
    if not generated:
        return check_item("Evaluation Engine 정상 동작", "fail", "Writer 출력이 없어 평가할 수 없습니다.")
    try:
        result = validate_v2(
            generated,
            rules=rules,
            product={"product_name": "감사 테스트 러닝 밴드", "category": "운동용품"},
            db_path=db_path,
        )
        ok = all(key in result for key in ("seo_score", "natural_score", "experience_score"))
        return check_item(
            "Evaluation Engine 정상 동작",
            "pass" if ok else "fail",
            "Evaluation Engine 점수 계산 완료" if ok else "필수 점수가 누락되었습니다.",
            {"seo_score": result.get("seo_score"), "natural_score": result.get("natural_score")},
        )
    except Exception as error:
        return check_item("Evaluation Engine 정상 동작", "fail", str(error))


def check_scheduler(config: dict[str, Any], rules_path: str | Path) -> dict[str, Any]:
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_config = {
                **config,
                "db": str(Path(temp_dir) / "audit_scheduler.db"),
                "rules": str(rules_path),
                "output_dir": str(Path(temp_dir) / "scheduler_output"),
                "analyze_images": False,
                "max_retries": 1,
            }
            result = run_scheduler_once(temp_config, collector_provider=lambda: [])
        return check_item(
            "Scheduler 정상 동작",
            "pass" if result["failed"] == 0 else "fail",
            "Scheduler dry run 완료",
            result,
        )
    except Exception as error:
        return check_item("Scheduler 정상 동작", "fail", str(error))


def check_dashboard(db_path: str | Path) -> dict[str, Any]:
    try:
        status = collect_admin_status(db_path)
        required = {"today_campaigns", "generated_posts", "pending_review", "draft_saved"}
        ok = required.issubset(status.get("metrics", {}))
        return check_item(
            "Dashboard 정상 동작",
            "pass" if ok else "fail",
            "Dashboard 집계 로드 완료" if ok else "Dashboard 필수 지표가 누락되었습니다.",
            status.get("metrics", {}),
        )
    except Exception as error:
        return check_item("Dashboard 정상 동작", "fail", str(error))


def check_performance_tracker(db_path: str | Path) -> dict[str, Any]:
    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            report = run_performance_tracking(
                {"posts": [{"post_id": "audit-post", "title": "감사 글", "views": 10, "likes": 1, "comments": 0}]},
                Path(temp_dir) / "audit_performance.db",
            )
        ok = "writer_engine_feedback" in report and "ai_retraining_data" in report
        return check_item(
            "Performance Tracker 정상 동작",
            "pass" if ok else "fail",
            "Performance Tracker 리포트 생성 완료" if ok else "성과 리포트 필드가 누락되었습니다.",
            {"total_posts": report.get("total_posts", 0)},
        )
    except Exception as error:
        return check_item("Performance Tracker 정상 동작", "fail", str(error))


def check_environment() -> dict[str, Any]:
    required = {
        "OPENAI_API_KEY": bool(os.environ.get("OPENAI_API_KEY")),
        "NAVER_ID": bool(os.environ.get("NAVER_ID")),
        "NAVER_PASSWORD": bool(os.environ.get("NAVER_PASSWORD")),
    }
    missing = [name for name, exists in required.items() if not exists]
    if not missing:
        return check_item("환경변수 검사", "pass", "필수 환경변수가 모두 설정되어 있습니다.", required)
    return check_item(
        "환경변수 검사",
        "warn",
        "일부 운영 환경변수가 없습니다. 실제 외부 연동 전 설정이 필요합니다.",
        {"missing": missing},
    )


def check_openai_api(connect_openai: bool = False) -> dict[str, Any]:
    has_key = bool(os.environ.get("OPENAI_API_KEY"))
    if not has_key:
        return check_item("OpenAI API 연결 검사", "warn", "OPENAI_API_KEY가 없어 연결 테스트를 건너뜁니다.")
    if not connect_openai:
        return check_item("OpenAI API 연결 검사", "pass", "OPENAI_API_KEY가 설정되어 있습니다. 네트워크 호출은 생략했습니다.")
    return check_item("OpenAI API 연결 검사", "warn", "실제 OpenAI 호출 모드는 현재 감사에서 비활성화되어 있습니다.")


def check_playwright(node_path: str | Path = DEFAULT_NODE) -> dict[str, Any]:
    node_path = Path(node_path)
    if not node_path.exists():
        return check_item("Playwright 브라우저 검사", "fail", "Node 실행 파일을 찾을 수 없습니다.", {"node": str(node_path)})
    node_root = node_path.parents[1] if len(node_path.parents) > 1 else node_path.parent
    candidates = []
    pnpm_root = node_root / "node_modules" / ".pnpm"
    if pnpm_root.exists():
        candidates.extend(sorted(pnpm_root.glob("playwright@*/node_modules/playwright/index.mjs")))
    candidates.append(node_root / "node_modules" / "playwright" / "index.mjs")
    module_path = next((path for path in candidates if path.exists()), None)
    if not module_path:
        return check_item("Playwright 브라우저 검사", "fail", "Playwright 모듈 파일을 찾을 수 없습니다.")
    module_url = module_path.resolve().as_uri()
    try:
        completed = subprocess.run(
            [
                str(node_path),
                "-e",
                f"import('{module_url}').then(()=>console.log('ok')).catch(e=>{{console.error(e.message);process.exit(1)}})",
            ],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if completed.returncode == 0:
            return check_item("Playwright 브라우저 검사", "pass", "Playwright 모듈 로드 성공")
        return check_item("Playwright 브라우저 검사", "fail", completed.stderr.strip() or completed.stdout.strip())
    except Exception as error:
        return check_item("Playwright 브라우저 검사", "fail", str(error))


def check_naver_login_config() -> dict[str, Any]:
    config_exists = NAVER_CONFIG.exists()
    has_env = bool(os.environ.get("NAVER_ID") and os.environ.get("NAVER_PASSWORD"))
    if config_exists and has_env:
        return check_item("네이버 로그인 검사", "pass", "네이버 로그인 설정과 환경변수가 준비되어 있습니다.")
    missing = []
    if not config_exists:
        missing.append(str(NAVER_CONFIG))
    if not has_env:
        missing.extend(["NAVER_ID", "NAVER_PASSWORD"])
    return check_item(
        "네이버 로그인 검사",
        "warn",
        "실제 로그인 전 설정이 더 필요합니다. CAPTCHA는 수동 개입 설계입니다.",
        {"missing": missing},
    )


def check_draft_uploader(db_path: str | Path) -> dict[str, Any]:
    try:
        with closing(sqlite3.connect(db_path)) as connection:
            initialize_draft_database(connection)
            tables_ready = True
        if not NAVER_CONFIG.exists():
            return check_item("Draft Uploader 검사", "warn", "네이버 업로더 설정 파일이 없습니다.")
        return check_item(
            "Draft Uploader 검사",
            "pass" if tables_ready else "fail",
            "Draft Uploader DB 테이블과 설정 파일이 준비되어 있습니다.",
        )
    except Exception as error:
        return check_item("Draft Uploader 검사", "fail", str(error))


def check_folders(paths: list[str | Path]) -> dict[str, Any]:
    results = {str(path): writable_dir(path) for path in paths}
    failed = [path for path, ok in results.items() if not ok]
    return check_item(
        "폴더 권한 검사",
        "pass" if not failed else "fail",
        "필요 폴더 쓰기 권한 확인 완료" if not failed else "쓰기 권한이 없는 폴더가 있습니다.",
        {"folders": results},
    )


def check_log_files(db_path: str | Path) -> dict[str, Any]:
    try:
        with closing(sqlite3.connect(db_path)) as connection:
            initialize_scheduler_database(connection)
            initialize_draft_database(connection)
            scheduler_ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='scheduler_logs'"
            ).fetchone()
            draft_ready = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='draft_upload_logs'"
            ).fetchone()
        ok = bool(scheduler_ready and draft_ready)
        return check_item(
            "로그 파일 생성 검사",
            "pass" if ok else "fail",
            "scheduler_logs와 draft_upload_logs 테이블 준비 완료" if ok else "로그 테이블이 누락되었습니다.",
        )
    except Exception as error:
        return check_item("로그 파일 생성 검사", "fail", str(error))


def calculate_score(checks: list[dict[str, Any]]) -> int:
    if not checks:
        return 0
    return round(sum(status_score(check["status"]) for check in checks) / len(checks))


def recommendations(checks: list[dict[str, Any]]) -> list[str]:
    items = []
    for check in checks:
        if check["status"] == "fail":
            items.append(f"[필수] {check['name']}: {check['message']}")
        elif check["status"] == "warn":
            items.append(f"[권장] {check['name']}: {check['message']}")
    if not items:
        items.append("현재 감사 기준으로 즉시 운영 가능한 상태입니다.")
    return items


def run_production_audit(
    db_path: str | Path,
    rules_path: str | Path,
    scheduler_config_path: str | Path,
    output_path: str | Path | None = None,
    connect_openai: bool = False,
) -> dict[str, Any]:
    project_dir = Path(__file__).resolve().parent
    db_path = Path(db_path)
    rules_path = Path(rules_path)
    scheduler_config_path = Path(scheduler_config_path)
    started_at = utc_now()
    rules = load_json(rules_path) if rules_path.exists() else {}
    scheduler_config = load_json(scheduler_config_path) if scheduler_config_path.exists() else {}

    checks: list[dict[str, Any]] = []
    checks.append(check_collector(db_path))
    checks.append(check_image_analyzer())
    writer_check, generated = check_writer_engine(rules)
    checks.append(writer_check)
    checks.append(check_evaluation_engine(generated, rules, db_path))
    checks.append(check_scheduler(scheduler_config, rules_path))
    checks.append(check_dashboard(db_path))
    checks.append(check_performance_tracker(db_path))
    checks.append(sqlite_integrity(db_path))
    checks.append(check_environment())
    checks.append(check_openai_api(connect_openai=connect_openai))
    checks.append(check_playwright())
    checks.append(check_naver_login_config())
    checks.append(check_draft_uploader(db_path))
    checks.append(check_folders([project_dir / "result", project_dir / "result" / "scheduler", project_dir / "result" / "audit"]))
    checks.append(check_log_files(db_path))

    critical_errors = [check for check in checks if check["status"] == "fail"]
    warnings = [check for check in checks if check["status"] == "warn"]
    report = {
        "report_id": f"production-audit-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
        "started_at": started_at,
        "finished_at": utc_now(),
        "operational_readiness_score": calculate_score(checks),
        "critical_errors": critical_errors,
        "warnings": warnings,
        "recommendations": recommendations(checks),
        "checks": checks,
    }
    if output_path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run production readiness audit.")
    parser.add_argument("--db", default="result/blog_analysis.db")
    parser.add_argument("--rules", default="result/blog_rules.json")
    parser.add_argument("--scheduler-config", default="sample_data/scheduler_config.json")
    parser.add_argument("--output", default="result/production_report.json")
    parser.add_argument("--connect-openai", action="store_true", help="Reserved for explicit live OpenAI checks")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report = run_production_audit(
        db_path=args.db,
        rules_path=args.rules,
        scheduler_config_path=args.scheduler_config,
        output_path=args.output,
        connect_openai=args.connect_openai,
    )
    print(
        json.dumps(
            {
                "operational_readiness_score": report["operational_readiness_score"],
                "critical_errors": len(report["critical_errors"]),
                "warnings": len(report["warnings"]),
                "output": str(Path(args.output).resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

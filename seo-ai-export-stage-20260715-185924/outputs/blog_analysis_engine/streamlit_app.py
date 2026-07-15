from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st

from admin_dashboard import collect_admin_status, performance_summary
from auto_pipeline import approve_pipeline_run, list_pipeline_runs, load_pipeline_run, run_pipeline
from campaign_batch_tester import load_latest_report, run_batch_test
from naver_draft_uploader import DEFAULT_CONFIG as NAVER_CONFIG, upload_approved_draft
from production_audit import run_production_audit
from scheduler import latest_scheduler_log, load_scheduler_config, run_scheduler_once
from validation_engine import load_json


PROJECT_DIR = Path(__file__).resolve().parent
DEFAULT_RULES = PROJECT_DIR / "result" / "blog_rules.json"
DEFAULT_PRODUCT = PROJECT_DIR / "sample_data" / "product.json"
DEFAULT_DB = PROJECT_DIR / "result" / "blog_analysis.db"
DEFAULT_OUTPUT = PROJECT_DIR / "result" / "generated_post.json"
DEFAULT_SCHEDULER_CONFIG = PROJECT_DIR / "sample_data" / "scheduler_config.json"
DEFAULT_PRODUCTION_REPORT = PROJECT_DIR / "result" / "production_report.json"


def render_admin_dashboard(db_path: Path) -> None:
    status = collect_admin_status(db_path)
    metrics = status["metrics"]
    st.subheader("Admin Dashboard V1")
    control_column, log_column = st.columns([1, 2])
    with control_column:
        if st.button("지금 실행", type="primary", use_container_width=True):
            try:
                scheduler_config = load_scheduler_config(DEFAULT_SCHEDULER_CONFIG)
                scheduler_config["db"] = str(DEFAULT_DB)
                scheduler_config["rules"] = str(DEFAULT_RULES)
                scheduler_config["output_dir"] = str(PROJECT_DIR / "result" / "scheduler")
                result = run_scheduler_once(scheduler_config)
                st.session_state["scheduler_result"] = result
                st.success("Scheduler 실행 완료")
            except Exception as error:
                st.error(f"Scheduler 실행 실패: {error}")
    with log_column:
        latest_log = latest_scheduler_log(db_path)
        if latest_log:
            st.caption(
                f"최근 실행: {latest_log['started_at']} | 상태: {latest_log['status']} | 처리: {latest_log['processed_count']}"
            )
            if latest_log.get("error_message"):
                st.warning(latest_log["error_message"])
        else:
            st.caption("아직 Scheduler 실행 로그가 없습니다.")
    if "scheduler_result" in st.session_state:
        st.json(st.session_state["scheduler_result"])

    first_row = st.columns(5)
    first_row[0].metric("오늘 수집 캠페인", metrics["today_campaigns"])
    first_row[1].metric("생성 완료 글", metrics["generated_posts"])
    first_row[2].metric("검수 대기", metrics["pending_review"])
    first_row[3].metric("임시저장 완료", metrics["draft_saved"])
    first_row[4].metric("발행 완료", metrics["published_posts"])

    second_row = st.columns(2)
    second_row[0].metric("평균 SEO", f"{metrics['average_seo']}점")
    second_row[1].metric("평균 자연스러움", f"{metrics['average_natural']}점")

    performance = performance_summary(status["latest_performance_report"])
    report_column, feedback_column, image_column = st.columns(3)
    with report_column:
        st.markdown("**최근 Performance Report**")
        if performance:
            st.caption(performance.get("created_at", ""))
            st.write(f"분석 글 수: {performance.get('total_posts', 0)}")
            st.write(f"총 조회수: {performance.get('total_views', 0)}")
            st.write(f"평균 성과: {performance.get('average_performance_score', 0)}")
            if performance.get("top_post"):
                st.success(f"상위 글: {performance['top_post']}")
        else:
            st.info("아직 성과 리포트가 없습니다.")
    with feedback_column:
        st.markdown("**최근 Writer Feedback**")
        feedback = status["latest_writer_feedback"]
        if feedback:
            title_rules = feedback.get("title_generation_rules", {})
            content_rules = feedback.get("content_rules", {})
            st.write("제목 키워드:", ", ".join(title_rules.get("include_keywords", [])[:5]) or "-")
            st.write("권장 글 유형:", ", ".join(content_rules.get("recommended_article_types", [])[:3]) or "-")
            notes = feedback.get("writer_notes", [])
            if notes:
                st.caption(notes[0])
        else:
            st.info("최근 Writer Feedback이 없습니다.")
    with image_column:
        st.markdown("**최근 Image Analysis**")
        image_analysis = status["latest_image_analysis"]
        if image_analysis:
            st.caption(image_analysis.get("campaign_id", ""))
            st.write("제품 유형:", image_analysis.get("product_type", "-"))
            st.write("색상:", ", ".join(image_analysis.get("colors", [])[:4]) or "-")
            st.write("특징:", ", ".join(image_analysis.get("features", [])[:4]) or "-")
        else:
            st.info("최근 이미지 분석이 없습니다.")
    with st.expander("Production Readiness Audit", expanded=False):
        if st.button("운영 준비 점검 실행", use_container_width=True):
            try:
                audit = run_production_audit(
                    db_path=DEFAULT_DB,
                    rules_path=DEFAULT_RULES,
                    scheduler_config_path=DEFAULT_SCHEDULER_CONFIG,
                    output_path=DEFAULT_PRODUCTION_REPORT,
                )
                st.session_state["production_audit"] = audit
                st.success("운영 준비 점검 완료")
            except Exception as error:
                st.error(f"운영 준비 점검 실패: {error}")
        audit = st.session_state.get("production_audit")
        if not audit and DEFAULT_PRODUCTION_REPORT.exists():
            try:
                audit = json.loads(DEFAULT_PRODUCTION_REPORT.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                audit = None
        if audit:
            st.metric("운영 준비 점수", f"{audit['operational_readiness_score']}점")
            st.write(f"치명적 오류: {len(audit['critical_errors'])}개")
            st.write(f"경고: {len(audit['warnings'])}개")
            if audit["critical_errors"]:
                st.error(audit["critical_errors"][0]["message"])
            elif audit["warnings"]:
                st.warning(audit["warnings"][0]["message"])
            else:
                st.success("운영 준비 상태가 양호합니다.")
    st.divider()


def score_card(label: str, value: int) -> None:
    st.metric(label, f"{value}점")
    st.progress(value / 100)


def score_chart(scores: dict) -> None:
    labels = {
        "seo_score": "SEO",
        "natural_score": "자연스러움",
        "experience_score": "실사용 경험",
        "trust_score": "E-E-A-T 신뢰도",
        "engagement_score": "체류 가능성",
    }
    items = [(labels[key], scores[key]) for key in labels]
    cards = st.columns(5)
    for column, (label, score) in zip(cards, items):
        with column:
            score_card(label, score)
    chart_data = pd.DataFrame(items, columns=["평가 항목", "점수"]).set_index("평가 항목")
    st.bar_chart(chart_data, y="점수", horizontal=True)


def render_result(result: dict) -> None:
    st.subheader("파이프라인 결과")
    if result.get("article_type_label"):
        st.info(f"글 유형: {result['article_type_label']}")
    score_chart(result["scores"])
    st.subheader("제목 후보")
    for index, title in enumerate(result["title_candidates"], start=1):
        st.write(f"{index}. {title}")
    st.subheader("생성 본문")
    st.text_area("생성된 글", result["content"], height=360)
    st.write(" ".join(result["hashtags"]))
    st.download_button(
        "generated_post.json 다운로드",
        data=json.dumps(result, ensure_ascii=False, indent=2),
        file_name="generated_post.json",
        mime="application/json",
        use_container_width=True,
    )
    pipeline_run_id = result.get("pipeline_run_id")
    if pipeline_run_id:
        st.divider()
        st.subheader("Naver Draft Uploader V1")
        approved = bool(result.get("approved"))
        st.caption("검수 승인된 글만 네이버 블로그 임시저장으로 보냅니다. 자동 발행은 하지 않습니다.")
        approve_column, draft_column = st.columns(2)
        with approve_column:
            if st.button("검수 승인", use_container_width=True, disabled=approved):
                approval = approve_pipeline_run(DEFAULT_DB, pipeline_run_id)
                st.session_state["pipeline_result"]["approved"] = True
                st.session_state["pipeline_result"]["approved_at"] = approval["approved_at"]
                st.success("검수 승인 완료")
        with draft_column:
            if st.button("임시저장", use_container_width=True, disabled=not approved):
                try:
                    draft_result = upload_approved_draft(
                        DEFAULT_DB,
                        pipeline_run_id=pipeline_run_id,
                        config_path=NAVER_CONFIG,
                    )
                    st.session_state["last_draft_result"] = draft_result
                    st.success("네이버 임시저장 완료")
                    st.json(draft_result)
                except Exception as error:
                    st.error(f"임시저장 실패: {error}")
        if "last_draft_result" in st.session_state:
            st.json(st.session_state["last_draft_result"])


def render_batch_dashboard(report: dict) -> None:
    st.subheader("Campaign Batch Tester")
    st.caption(f"최근 {report['requested_count']}건 요청, 실제 {report['tested_count']}건 평가")
    rows = [
        {
            "캠페인명": result["campaign_name"],
            "제목": result["title_score"],
            "SEO": result["seo_score"],
            "자연스러움": result["natural_score"],
            "경험": result["experience_score"],
            "신뢰도": result["trust_score"],
            "참여도": result["engagement_score"],
            "평균": result["average_score"],
        }
        for result in report["results"]
    ]
    if rows:
        frame = pd.DataFrame(rows)
        st.dataframe(frame, use_container_width=True, hide_index=True)
        st.bar_chart(frame.set_index("캠페인명")[["SEO", "자연스러움", "경험", "신뢰도", "참여도"]])
    st.subheader("80점 미만 자동 표시")
    if report["low_score_posts"]:
        for item in report["low_score_posts"]:
            st.warning(f"{item['campaign_name']} | 평균 {item['average_score']}점")
    else:
        st.success("80점 미만 항목이 없습니다.")
    st.subheader("상위 5개 자동 추천")
    for index, item in enumerate(report["recommended_top_5"], start=1):
        st.write(f"{index}. {item['campaign_name']} | 평균 {item['average_score']}점")
    st.subheader("하위 5개 문제점 분석")
    for item in report["bottom_5_analysis"]:
        with st.expander(f"{item['campaign_name']} | 평균 {item['average_score']}점"):
            if item["issues"]:
                for issue in item["issues"]:
                    st.write(f"- {issue}")
            else:
                st.write("주요 이슈가 감지되지 않았습니다.")
    st.download_button(
        "campaign_test_report.json 다운로드",
        data=json.dumps(report, ensure_ascii=False, indent=2),
        file_name="campaign_test_report.json",
        mime="application/json",
        use_container_width=True,
    )


def latest_campaign(db_path: Path) -> dict | None:
    if not db_path.exists():
        return None
    with closing(sqlite3.connect(db_path)) as connection:
        try:
            row = connection.execute(
                """
                SELECT campaign_id, title, link, pipeline_run_id
                FROM collected_campaigns
                ORDER BY last_seen_at DESC
                LIMIT 1
                """
            ).fetchone()
        except sqlite3.OperationalError:
            return None
    if not row:
        return None
    return dict(zip(["campaign_id", "title", "link", "pipeline_run_id"], row))


def latest_image_analysis(db_path: Path) -> dict | None:
    if not db_path.exists():
        return None
    with closing(sqlite3.connect(db_path)) as connection:
        try:
            row = connection.execute(
                "SELECT campaign_id, analysis_json FROM image_analyses ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
        except sqlite3.OperationalError:
            return None
    return {"campaign_id": row[0], **json.loads(row[1])} if row else None


st.set_page_config(page_title="Auto Pipeline V1", page_icon="⚙️", layout="wide")
st.title("Auto Pipeline V1")
st.caption("제품 정보를 입력하면 글 생성, V2 품질 평가, SQLite 저장까지 자동으로 수행합니다.")

render_admin_dashboard(DEFAULT_DB)

rules = load_json(DEFAULT_RULES)
sample = load_json(DEFAULT_PRODUCT)
batch_output_dir = PROJECT_DIR / "result" / "batch_test"

with st.sidebar:
    st.header("최근 실행 이력")
    runs = list_pipeline_runs(DEFAULT_DB)
    if runs:
        options = {f"{run['created_at'][:19]} | {run['product_name']}": run["pipeline_run_id"] for run in runs}
        selected_label = st.selectbox("저장된 결과", ["선택 안 함", *options])
        if st.button("최신 결과 불러오기", use_container_width=True):
            stored = load_pipeline_run(DEFAULT_DB, runs[0]["pipeline_run_id"])
            if stored:
                st.session_state["pipeline_result"] = {
                    "pipeline_run_id": stored["pipeline_run_id"],
                    "created_at": stored["created_at"],
                    "approved": stored["approved"],
                    "approved_at": stored["approved_at"],
                    **stored["generated_post"],
                }
        if selected_label != "선택 안 함":
            stored = load_pipeline_run(DEFAULT_DB, options[selected_label])
            if stored:
                st.session_state["pipeline_result"] = {
                    "pipeline_run_id": stored["pipeline_run_id"],
                    "created_at": stored["created_at"],
                    "approved": stored["approved"],
                    "approved_at": stored["approved_at"],
                    **stored["generated_post"],
                }
    else:
        st.caption("저장된 실행 결과가 없습니다.")
    campaign = latest_campaign(DEFAULT_DB)
    if campaign:
        st.divider()
        st.subheader("최근 수집 캠페인")
        st.write(campaign["title"])
        st.caption(campaign["campaign_id"])
        st.link_button("수집 링크 열기", campaign["link"], use_container_width=True)
    image_analysis = latest_image_analysis(DEFAULT_DB)
    if image_analysis:
        st.divider()
        st.subheader("최근 이미지 분석")
        st.caption(image_analysis["campaign_id"])
        st.json(image_analysis)

if runs and "pipeline_result" not in st.session_state:
    stored = load_pipeline_run(DEFAULT_DB, runs[0]["pipeline_run_id"])
    if stored:
        st.session_state["pipeline_result"] = {
            "pipeline_run_id": stored["pipeline_run_id"],
            "created_at": stored["created_at"],
            "approved": stored["approved"],
            "approved_at": stored["approved_at"],
            **stored["generated_post"],
        }

st.subheader("제품 정보 입력")
product_name = st.text_input("제품명", value=sample.get("name", ""))
category = st.text_input("카테고리", value=sample.get("category", ""))
features_text = st.text_area(
    "특징",
    value="\n".join(sample.get("features", [])),
    help="특징을 한 줄에 하나씩 입력하세요.",
    height=120,
)
with st.expander("후기 품질을 높이는 추가 정보"):
    keyword = st.text_input("핵심 키워드", value=sample.get("keyword", product_name))
    experience = st.text_area("개인 경험", value=sample.get("personal_experience", ""), height=90)
    problem = st.text_area("문제 상황", value=sample.get("problem", ""), height=90)
    usage = st.text_area("사용 상황", value=sample.get("usage", ""), height=90)

if st.button("자동 생성 및 검수 실행", type="primary", use_container_width=True):
    product = {
        "product_name": product_name,
        "category": category,
        "features": [line.strip() for line in features_text.splitlines() if line.strip()],
        "keyword": keyword,
        "personal_experience": experience,
        "problem": problem,
        "usage": usage,
    }
    try:
        result = run_pipeline(product, rules, DEFAULT_DB, DEFAULT_OUTPUT)
        result["approved"] = False
        result["approved_at"] = None
        st.session_state["pipeline_result"] = result
        st.success("글 생성, V2 평가, SQLite 저장을 완료했습니다.")
    except ValueError as error:
        st.error(str(error))

if "pipeline_result" in st.session_state:
    render_result(st.session_state["pipeline_result"])

st.divider()
if st.button("최근 캠페인 10건 배치 테스트", use_container_width=True):
    st.session_state["batch_report"] = run_batch_test(
        DEFAULT_DB,
        rules,
        batch_output_dir,
        limit=10,
        report_path=batch_output_dir / "campaign_test_report.json",
    )
if "batch_report" not in st.session_state:
    latest_report = load_latest_report(DEFAULT_DB)
    if latest_report:
        st.session_state["batch_report"] = latest_report
if "batch_report" in st.session_state:
    render_batch_dashboard(st.session_state["batch_report"])

st.info("체류 가능성과 GPT 문체 점수는 실제 사용자 행동 데이터가 연결되기 전까지 휴리스틱 예측입니다.")

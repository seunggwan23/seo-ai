import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from admin_dashboard import collect_admin_status, performance_summary
from auto_pipeline import approve_pipeline_run, save_pipeline_result
from blog_connector import save_campaign
from image_analyzer import save_analysis as save_image_analysis
from naver_draft_uploader import save_draft_result
from performance_tracker import run_performance_tracking


class AdminDashboardTest(unittest.TestCase):
    def _seed_pipeline(self, db_path: Path, pipeline_run_id: str, seo: int, natural: int) -> None:
        product = {"product_name": "테스트 밴드", "category": "운동용품", "features": ["가벼움"]}
        generated_post = {
            "title_candidates": ["테스트 밴드 후기"],
            "content": "실사용 후기입니다.",
            "hashtags": ["#운동"],
            "scores": {
                "seo_score": seo,
                "natural_score": natural,
                "experience_score": 80,
                "trust_score": 80,
                "engagement_score": 80,
            },
        }
        validation = generated_post["scores"]
        save_pipeline_result(
            db_path,
            pipeline_run_id,
            datetime.now(timezone.utc).isoformat(),
            product,
            generated_post,
            validation,
        )

    def test_collects_admin_status_from_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "admin.db"
            self._seed_pipeline(db_path, "run-1", 90, 82)
            self._seed_pipeline(db_path, "run-2", 70, 78)
            approve_pipeline_run(db_path, "run-1")
            with closing(sqlite3.connect(db_path)) as connection:
                with connection:
                    save_campaign(
                        connection,
                        {
                            "campaign_id": "campaign-1",
                            "title": "오늘 캠페인",
                            "description": "설명",
                            "images": [],
                            "link": "https://example.com",
                        },
                        "run-1",
                    )
            save_draft_result(
                db_path,
                {
                    "pipeline_run_id": "run-1",
                    "campaign_id": "campaign-1",
                    "title": "테스트 밴드 후기",
                },
                {
                    "success": True,
                    "draft_id": "draft-1",
                    "draft_url": "https://blog.naver.com/draft-1",
                    "saved_at": "2026-07-15T00:00:00+00:00",
                },
            )
            run_performance_tracking(
                {
                    "posts": [
                        {
                            "post_id": "post-1",
                            "pipeline_run_id": "run-1",
                            "title": "테스트 밴드 후기",
                            "views": 1000,
                            "likes": 10,
                            "comments": 2,
                        }
                    ]
                },
                db_path,
            )
            save_image_analysis(
                db_path,
                "image-1",
                "2026-07-15T00:00:00+00:00",
                "campaign-1",
                [],
                {
                    "product_type": "밴드",
                    "features": ["탄성"],
                    "materials": ["고무"],
                    "colors": ["검정"],
                    "usage_scenarios": ["홈트"],
                    "selling_points": ["휴대성"],
                },
                "test-model",
            )

            status = collect_admin_status(db_path)

        metrics = status["metrics"]
        self.assertEqual(metrics["today_campaigns"], 1)
        self.assertEqual(metrics["generated_posts"], 2)
        self.assertEqual(metrics["pending_review"], 1)
        self.assertEqual(metrics["draft_saved"], 1)
        self.assertEqual(metrics["published_posts"], 1)
        self.assertEqual(metrics["average_seo"], 80.0)
        self.assertEqual(metrics["average_natural"], 80.0)
        self.assertIsNotNone(status["latest_performance_report"])
        self.assertIsNotNone(status["latest_writer_feedback"])
        self.assertEqual(status["latest_image_analysis"]["product_type"], "밴드")

    def test_performance_summary_handles_empty_report(self) -> None:
        self.assertEqual(performance_summary(None), {})

    def test_missing_database_returns_empty_status(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            status = collect_admin_status(Path(temp_dir) / "missing.db")
        self.assertEqual(status["metrics"]["generated_posts"], 0)
        self.assertIsNone(status["latest_image_analysis"])


if __name__ == "__main__":
    unittest.main()

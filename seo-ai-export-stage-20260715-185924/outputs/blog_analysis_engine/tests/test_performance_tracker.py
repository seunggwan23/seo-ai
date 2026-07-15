import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from auto_pipeline import save_pipeline_result
from performance_tracker import run_performance_tracking


class PerformanceTrackerTest(unittest.TestCase):
    def _seed_generated_post(self, db_path: Path, pipeline_run_id: str) -> None:
        product = {
            "product_name": "테스트 홈트 밴드",
            "category": "운동용품",
            "features": ["초보자용", "가벼운 탄성"],
        }
        generated_post = {
            "article_type": "usage_review",
            "article_type_label": "실사용 후기형",
            "title_candidates": ["홈트 밴드 실사용 후기"],
            "content": "집에서 운동할 때 실제로 사용한 경험을 바탕으로 장단점을 정리했습니다.",
            "hashtags": ["#홈트", "#운동용품"],
            "scores": {
                "seo_score": 88,
                "natural_score": 84,
                "experience_score": 87,
                "trust_score": 82,
                "engagement_score": 80,
            },
        }
        validation = {
            "seo_score": 88,
            "natural_score": 84,
            "experience_score": 87,
            "trust_score": 82,
            "engagement_score": 80,
        }
        save_pipeline_result(
            db_path,
            pipeline_run_id,
            "2026-06-21T00:00:00+00:00",
            product,
            generated_post,
            validation,
        )

    def test_tracking_saves_report_and_training_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "performance.db"
            output_path = Path(temp_dir) / "performance_report.json"
            self._seed_generated_post(db_path, "run-high")
            metrics = {
                "posts": [
                    {
                        "post_id": "post-high",
                        "pipeline_run_id": "run-high",
                        "title": "홈트 밴드 실사용 후기",
                        "views": 2100,
                        "likes": 45,
                        "comments": 12,
                        "published_at": "2026-06-01",
                    },
                    {
                        "post_id": "post-low",
                        "title": "운동용품 간단 소개",
                        "views": 120,
                        "likes": 2,
                        "comments": 0,
                        "published_at": "2026-06-03",
                    },
                ]
            }

            report = run_performance_tracking(metrics, db_path, output_path)
            exported = json.loads(output_path.read_text(encoding="utf-8"))

            with closing(sqlite3.connect(db_path)) as connection:
                performance_rows = connection.execute(
                    "SELECT COUNT(*) FROM published_post_performance"
                ).fetchone()[0]
                report_rows = connection.execute("SELECT COUNT(*) FROM performance_reports").fetchone()[0]
                training_rows = connection.execute(
                    "SELECT COUNT(*) FROM performance_training_data"
                ).fetchone()[0]

        self.assertEqual(report["total_posts"], 2)
        self.assertEqual(exported["report_id"], report["report_id"])
        self.assertEqual(performance_rows, 2)
        self.assertEqual(report_rows, 1)
        self.assertGreaterEqual(training_rows, 2)
        self.assertEqual(report["top_posts"][0]["post_id"], "post-high")
        self.assertIn("writer_engine_feedback", report)
        self.assertIn("ai_retraining_data", report)

    def test_bottom_post_analysis_is_created(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "performance.db"
            metrics = [
                {"post_id": "a", "title": "비교 리뷰", "views": 300, "likes": 10, "comments": 1},
                {"post_id": "b", "title": "짧은 소개", "views": 20, "likes": 0, "comments": 0},
            ]

            report = run_performance_tracking(metrics, db_path)

        self.assertEqual(report["bottom_posts"][0]["post_id"], "b")
        self.assertEqual(report["bottom_post_analysis"]["count"], 2)
        self.assertTrue(report["writer_engine_feedback"]["writer_notes"])


if __name__ == "__main__":
    unittest.main()

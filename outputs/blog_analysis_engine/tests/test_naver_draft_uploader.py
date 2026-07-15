import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from auto_pipeline import approve_pipeline_run, initialize_pipeline_database
from naver_draft_uploader import load_approved_post, upload_approved_draft


class NaverDraftUploaderTest(unittest.TestCase):
    def _seed_generated_post(self, db_path: Path, pipeline_run_id: str = "run-1") -> None:
        product = {
            "product_name": "테스트 홈트 밴드",
            "category": "운동용품",
            "source_images": [],
        }
        generated_post = {
            "title_candidates": ["테스트 홈트 밴드 실사용 후기"],
            "content": "집에서 운동할 때 실제로 써보니 장점과 아쉬운 점이 분명했습니다.",
            "hashtags": ["#홈트", "#운동용품"],
            "scores": {
                "seo_score": 84,
                "natural_score": 81,
                "experience_score": 82,
                "trust_score": 80,
                "engagement_score": 79,
            },
        }
        with closing(sqlite3.connect(db_path)) as connection:
            with connection:
                initialize_pipeline_database(connection)
                connection.execute(
                    """
                    INSERT INTO generated_posts (
                        pipeline_run_id, created_at, product_name, category,
                        product_json, generated_post_json, validation_json,
                        seo_score, natural_score, experience_score, trust_score, engagement_score
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pipeline_run_id,
                        "2026-06-21T00:00:00+00:00",
                        product["product_name"],
                        product["category"],
                        json.dumps(product, ensure_ascii=False),
                        json.dumps(generated_post, ensure_ascii=False),
                        json.dumps(generated_post["scores"], ensure_ascii=False),
                        84,
                        81,
                        82,
                        80,
                        79,
                    ),
                )

    def test_requires_approval_before_upload(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "draft.db"
            self._seed_generated_post(db_path)

            with self.assertRaises(ValueError):
                load_approved_post(db_path, "run-1")

    def test_upload_approved_draft_saves_result(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "draft.db"
            self._seed_generated_post(db_path)
            approve_pipeline_run(db_path, "run-1")

            result = upload_approved_draft(
                db_path,
                pipeline_run_id="run-1",
                uploader_provider=lambda payload: {
                    "success": True,
                    "draft_id": "draft-123",
                    "draft_url": "https://blog.naver.com/test/draft-123",
                    "saved_at": "2026-06-21T01:02:03+00:00",
                },
            )

            with closing(sqlite3.connect(db_path)) as connection:
                row = connection.execute(
                    "SELECT campaign_id, pipeline_run_id, title, draft_id, draft_url FROM draft_posts"
                ).fetchone()

        self.assertTrue(result["success"])
        self.assertEqual(result["draft_id"], "draft-123")
        self.assertEqual(row[1], "run-1")
        self.assertEqual(row[2], "테스트 홈트 밴드 실사용 후기")
        self.assertEqual(row[3], "draft-123")

    def test_failed_upload_writes_log(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "draft.db"
            self._seed_generated_post(db_path)
            approve_pipeline_run(db_path, "run-1")

            with self.assertRaises(RuntimeError):
                upload_approved_draft(
                    db_path,
                    pipeline_run_id="run-1",
                    uploader_provider=lambda payload: {
                        "success": False,
                        "error": "login failed",
                    },
                )

            with closing(sqlite3.connect(db_path)) as connection:
                log = connection.execute(
                    "SELECT level, message FROM draft_upload_logs ORDER BY id DESC LIMIT 1"
                ).fetchone()

        self.assertEqual(log[0], "error")
        self.assertIn("login failed", log[1])


if __name__ == "__main__":
    unittest.main()

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from auto_pipeline import list_pipeline_runs, load_pipeline_run, run_pipeline
from validation_engine import load_json


PROJECT_DIR = Path(__file__).resolve().parents[1]


class AutoPipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_json(PROJECT_DIR / "result" / "blog_rules.json")
        self.product = {
            "product_name": "테스트 러닝벨트",
            "category": "러닝",
            "features": ["휴대폰 수납", "길이 조절 스트랩", "가벼운 소재"],
        }

    def test_pipeline_generates_scores_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "pipeline.db"
            output_path = Path(temp_dir) / "generated_post.json"
            result = run_pipeline(self.product, self.rules, db_path, output_path)
            saved = json.loads(output_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["pipeline_run_id"], result["pipeline_run_id"])
        self.assertEqual(len(result["title_candidates"]), 10)
        self.assertIn("article_type", result)
        self.assertEqual(
            set(result["scores"]),
            {"seo_score", "natural_score", "experience_score", "trust_score", "engagement_score"},
        )

    def test_pipeline_saves_all_results_to_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "pipeline.db"
            result = run_pipeline(self.product, self.rules, db_path)
            with closing(sqlite3.connect(db_path)) as connection:
                row_count = connection.execute("SELECT COUNT(*) FROM generated_posts").fetchone()[0]
            runs = list_pipeline_runs(db_path)
            stored = load_pipeline_run(db_path, result["pipeline_run_id"])
        self.assertEqual(row_count, 1)
        self.assertEqual(len(runs), 1)
        self.assertEqual(stored["generated_post"]["scores"], result["scores"])


if __name__ == "__main__":
    unittest.main()

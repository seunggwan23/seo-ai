import random
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from validation_engine import load_json
from writer_engine_v3 import ARTICLE_TYPES, generate_v3, latest_article_type, save_article_type


PROJECT_DIR = Path(__file__).resolve().parents[1]


class WriterEngineV3Test(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_json(PROJECT_DIR / "result" / "blog_rules.json")
        self.product = load_json(PROJECT_DIR / "sample_data" / "product.json")

    def test_v3_generates_pattern_specific_output(self) -> None:
        result = generate_v3(self.rules, self.product, previous_type="problem_solution", rng=random.Random(4))
        self.assertIn(result["article_type"], ARTICLE_TYPES)
        self.assertNotEqual(result["article_type"], "problem_solution")
        self.assertEqual(len(result["title_candidates"]), 10)
        self.assertIn("## 글 유형", result["content"])

    def test_pattern_history_prevents_consecutive_type(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "history.db"
            save_article_type(db_path, "usage_review", "테스트 제품")
            previous = latest_article_type(db_path)
            result = generate_v3(self.rules, self.product, previous_type=previous, rng=random.Random(1))
        self.assertEqual(previous, "usage_review")
        self.assertNotEqual(result["article_type"], previous)


if __name__ == "__main__":
    unittest.main()

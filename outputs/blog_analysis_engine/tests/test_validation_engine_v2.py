import unittest
from pathlib import Path

from validation_engine import load_json
from validation_engine_v2 import load_benchmark, validate_v2


PROJECT_DIR = Path(__file__).resolve().parents[1]


class ValidationEngineV2Test(unittest.TestCase):
    def setUp(self) -> None:
        self.writer_output = load_json(PROJECT_DIR / "result" / "writer_output.json")
        self.rules = load_json(PROJECT_DIR / "result" / "blog_rules.json")
        self.product = load_json(PROJECT_DIR / "sample_data" / "product.json")
        self.db_path = PROJECT_DIR / "result" / "blog_analysis.db"

    def test_v2_returns_required_scores(self) -> None:
        result = validate_v2(self.writer_output, self.rules, self.product, db_path=self.db_path)
        expected = {
            "seo_score",
            "natural_score",
            "experience_score",
            "trust_score",
            "engagement_score",
        }
        self.assertTrue(expected <= set(result))
        for key in expected:
            self.assertGreaterEqual(result[key], 0)
            self.assertLessEqual(result[key], 100)

    def test_v2_uses_sqlite_benchmark(self) -> None:
        benchmark = load_benchmark(self.db_path, self.rules)
        self.assertEqual(benchmark["source"], "sqlite_latest_run")
        self.assertGreater(benchmark["sample_size"], 0)

    def test_v2_downweights_low_confidence_benchmark(self) -> None:
        result = validate_v2(self.writer_output, self.rules, self.product, db_path=self.db_path)
        comparison = result["details"]["high_performance_comparison"]
        self.assertLess(comparison["confidence"], 0.1)
        self.assertGreaterEqual(result["seo_score"], 95)

    def test_v2_flags_advertising_and_weak_experience(self) -> None:
        poor_draft = {
            "title_candidates": ["러닝조끼 역대급 필수템"],
            "content": "무조건 구매하세요. 지금 구매하세요. 최고의 필수템입니다.",
            "hashtags": ["#러닝조끼"],
        }
        result = validate_v2(poor_draft, self.rules, self.product, db_path=self.db_path)
        self.assertLess(result["experience_score"], 50)
        self.assertLess(result["trust_score"], 50)
        self.assertTrue(result["details"]["advertising"]["oversell_phrases"])


if __name__ == "__main__":
    unittest.main()

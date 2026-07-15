import unittest
from pathlib import Path

from validation_engine import load_json, validate


PROJECT_DIR = Path(__file__).resolve().parents[1]


class ValidationEngineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.writer_output = load_json(PROJECT_DIR / "result" / "writer_output.json")
        self.rules = load_json(PROJECT_DIR / "result" / "blog_rules.json")
        self.product = load_json(PROJECT_DIR / "sample_data" / "product.json")

    def test_validate_returns_required_scores(self) -> None:
        result = validate(self.writer_output, self.rules, self.product)
        self.assertTrue(
            {"title_score", "seo_score", "natural_score", "conversion_score", "issues"}
            <= set(result)
        )
        self.assertGreaterEqual(result["title_score"], 0)
        self.assertLessEqual(result["title_score"], 100)
        self.assertEqual(result["details"]["keyword"], "러닝조끼")

    def test_validate_flags_poor_draft(self) -> None:
        poor_draft = {
            "title_candidates": ["제품 안내"],
            "content": "무조건 구매하세요. 최고의 필수템입니다. 같은 표현 반복. 같은 표현 반복. 같은 표현 반복.",
            "hashtags": [],
        }
        result = validate(poor_draft, self.rules, self.product)
        self.assertLess(result["seo_score"], 70)
        self.assertLess(result["conversion_score"], 50)
        self.assertTrue(result["issues"])

    def test_validate_detects_repeated_phrases(self) -> None:
        repeated = {**self.writer_output, "content": self.writer_output["content"] + "\n반복 문구 테스트 반복 문구 테스트 반복 문구 테스트 반복 문구 테스트"}
        result = validate(repeated, self.rules, self.product)
        self.assertTrue(result["details"]["natural"]["repeated_phrases"])


if __name__ == "__main__":
    unittest.main()

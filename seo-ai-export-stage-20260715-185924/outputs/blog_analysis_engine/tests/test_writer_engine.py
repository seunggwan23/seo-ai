import json
import tempfile
import unittest
from pathlib import Path

from writer_engine import BODY_MAX_LENGTH, BODY_MIN_LENGTH, generate, load_json


PROJECT_DIR = Path(__file__).resolve().parents[1]


class WriterEngineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_json(PROJECT_DIR / "result" / "blog_rules.json")
        self.product = load_json(PROJECT_DIR / "sample_data" / "product.json")

    def test_generate_returns_required_output(self) -> None:
        result = generate(self.rules, self.product)
        self.assertEqual(set(result), {"title_candidates", "content", "hashtags", "seo_score"})
        self.assertEqual(len(result["title_candidates"]), 10)
        self.assertGreaterEqual(len(result["content"]), BODY_MIN_LENGTH)
        self.assertLessEqual(len(result["content"]), BODY_MAX_LENGTH)
        self.assertGreaterEqual(result["content"].count("[사진 "), 8)
        self.assertGreaterEqual(result["seo_score"]["score"], 90)
        self.assertNotIn("#덤벨", result["hashtags"])
        self.assertNotIn("러닝조끼을", result["content"])
        self.assertNotIn("러닝조끼은", result["content"])

    def test_generate_removes_excessive_advertising_phrases(self) -> None:
        product = {**self.product, "personal_experience": "무조건 구매하세요. 역대급 필수템입니다."}
        result = generate(self.rules, product)
        self.assertNotIn("무조건", result["content"])
        self.assertNotIn("구매하세요", result["content"])
        self.assertNotIn("필수템", result["content"])

    def test_result_can_be_exported_as_json(self) -> None:
        result = generate(self.rules, self.product)
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "writer_output.json"
            path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
            exported = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(exported["title_candidates"], result["title_candidates"])

    def test_generate_uses_korean_particle_before_english_suffix(self) -> None:
        product = {**self.product, "name": "에어핏 러닝조끼 E2E"}
        result = generate(self.rules, product)
        self.assertNotIn("(을/를)", result["content"])
        self.assertNotIn("(은/는)", result["content"])


if __name__ == "__main__":
    unittest.main()

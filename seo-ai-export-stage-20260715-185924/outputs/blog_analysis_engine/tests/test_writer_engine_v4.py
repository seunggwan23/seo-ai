import json
import tempfile
import unittest
from pathlib import Path

from writer_engine_v4 import build_v4_rules, write_v4_rules


class WriterEngineV4Test(unittest.TestCase):
    def test_builds_human_review_rules(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "human_review.csv"
            csv_path.write_text(
                "\n".join(
                    [
                        "title,content,category",
                        '러닝 밴드 후기,"주 3회 러닝을 하면서 하프마라톤 준비용으로 써봤습니다. 다만 처음에는 탄성이 강해서 조금 아쉬웠습니다.",러닝',
                        '헬스 보호대 후기,"벤치프레스 80kg 세트에서 직접 착용했습니다. 여름에는 땀이 차는 점이 불편했습니다.",헬스',
                    ]
                ),
                encoding="utf-8",
            )
            performance_report = {
                "report_id": "report-1",
                "top_post_analysis": {
                    "average_title_length": 24,
                    "average_content_length": 1800,
                    "common_words": ["러닝", "후기", "루틴"],
                    "article_types": {"usage_review": 2},
                },
                "bottom_post_analysis": {
                    "common_words": ["간단", "소개"],
                },
                "writer_engine_feedback": {
                    "title_generation_rules": {
                        "include_keywords": ["러닝", "루틴"],
                        "avoid_overused_low_performance_words": ["간단"],
                        "target_length": 24,
                    },
                    "content_rules": {
                        "recommended_article_types": ["usage_review"],
                        "target_length": 1800,
                    },
                },
            }

            rules = build_v4_rules(csv_path, performance_report)

        self.assertEqual(rules["version"], "writer_engine_v4")
        self.assertTrue(rules["personal_experience_rules"]["learned_examples"])
        self.assertIn("벤치프레스 80kg", " ".join(rules["personal_experience_rules"]["learned_examples"]))
        self.assertIn("무조건", rules["advertising_control_rules"]["blocked_phrases"])
        self.assertTrue(rules["natural_cons_rules"]["learned_examples"])
        self.assertIn("러닝", rules["product_structure_rules"])
        self.assertEqual(
            rules["high_performance_rules"]["from_performance_report"]["recommended_article_types"],
            ["usage_review"],
        )

    def test_writes_writer_v4_rules_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "writer_v4_rules.json"
            rules = {
                "version": "writer_engine_v4",
                "source": {"human_review_count": 1},
            }

            write_v4_rules(output_path, rules)
            saved = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(saved["version"], "writer_engine_v4")


if __name__ == "__main__":
    unittest.main()

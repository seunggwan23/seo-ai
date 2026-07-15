import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from blog_connector import campaign_output, campaign_to_product, process_campaigns
from validation_engine import load_json


PROJECT_DIR = Path(__file__).resolve().parents[1]


class BlogConnectorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_json(PROJECT_DIR / "result" / "blog_rules.json")
        self.campaign = {
            "campaign_id": "campaign-001",
            "title": "테스트 러닝조끼",
            "description": "앞쪽 수납 공간. 길이 조절 스트랩. 가벼운 메시 소재.",
            "category": "러닝",
            "keyword": "러닝조끼",
            "images": ["image-01.jpg"],
            "link": "https://example.com/products/vest",
        }

    def test_campaign_output_matches_contract(self) -> None:
        output = campaign_output(self.campaign)
        self.assertEqual(set(output), {"campaign_id", "title", "description", "images", "link"})

    def test_campaign_is_sent_to_pipeline_only_once(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "connector.db"
            output_dir = Path(temp_dir) / "output"
            first = process_campaigns([self.campaign], db_path, self.rules, output_dir)
            second = process_campaigns([self.campaign], db_path, self.rules, output_dir)
            with closing(sqlite3.connect(db_path)) as connection:
                campaign_count = connection.execute("SELECT COUNT(*) FROM collected_campaigns").fetchone()[0]
                pipeline_count = connection.execute("SELECT COUNT(*) FROM generated_posts").fetchone()[0]
        self.assertTrue(first[0]["is_new"])
        self.assertFalse(second[0]["is_new"])
        self.assertEqual(campaign_count, 1)
        self.assertEqual(pipeline_count, 1)

    def test_campaign_product_mapping(self) -> None:
        product = campaign_to_product(self.campaign)
        self.assertEqual(product["product_name"], "테스트 러닝조끼")
        self.assertEqual(product["keyword"], "러닝조끼")
        self.assertGreaterEqual(len(product["features"]), 3)

    def test_campaign_image_analysis_is_sent_to_pipeline_fields(self) -> None:
        campaign = {
            **self.campaign,
            "image_analysis": {
                "product_type": "러닝조끼",
                "features": ["메시 소재"],
                "selling_points": ["가벼운 착용감"],
                "usage_scenarios": ["장거리 러닝"],
                "materials": ["메시"],
                "colors": ["검정"],
            },
        }
        product = campaign_to_product(campaign)
        self.assertEqual(product["category"], "러닝조끼")
        self.assertIn("메시 소재", product["features"])
        self.assertEqual(product["pros"], ["가벼운 착용감"])


if __name__ == "__main__":
    unittest.main()

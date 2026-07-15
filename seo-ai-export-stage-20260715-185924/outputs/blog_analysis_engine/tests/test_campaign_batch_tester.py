import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from blog_connector import save_campaign
from campaign_batch_tester import load_latest_report, run_batch_test
from validation_engine import load_json


PROJECT_DIR = Path(__file__).resolve().parents[1]


class CampaignBatchTesterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_json(PROJECT_DIR / "result" / "blog_rules.json")

    def test_batch_generates_report_and_sqlite_rows(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "batch.db"
            output_dir = Path(temp_dir) / "output"
            with closing(sqlite3.connect(db_path)) as connection:
                with connection:
                    for index in range(3):
                        save_campaign(
                            connection,
                            {
                                "campaign_id": f"batch-{index}",
                                "title": f"러닝조끼 테스트 {index}",
                                "description": "수납 공간. 조절 스트랩. 가벼운 소재.",
                                "images": [],
                                "link": f"https://example.com/{index}",
                            },
                            None,
                        )
            report_path = output_dir / "campaign_test_report.json"
            report = run_batch_test(db_path, self.rules, output_dir, limit=10, report_path=report_path)
            exported = json.loads(report_path.read_text(encoding="utf-8"))
            latest = load_latest_report(db_path)
            with closing(sqlite3.connect(db_path)) as connection:
                result_count = connection.execute("SELECT COUNT(*) FROM campaign_test_results").fetchone()[0]
        self.assertEqual(report["requested_count"], 10)
        self.assertEqual(report["tested_count"], 3)
        self.assertEqual(exported["batch_run_id"], report["batch_run_id"])
        self.assertEqual(latest["batch_run_id"], report["batch_run_id"])
        self.assertEqual(result_count, 3)
        self.assertEqual(len(report["recommended_top_5"]), 3)


if __name__ == "__main__":
    unittest.main()

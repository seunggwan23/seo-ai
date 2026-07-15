import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from blog_connector import save_campaign
from scheduler import (
    cron_line,
    latest_scheduler_log,
    run_scheduler_once,
    schedule_to_cron,
    windows_task_command,
)


class SchedulerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.project_dir = Path(__file__).resolve().parents[1]
        self.rules_path = self.project_dir / "result" / "blog_rules.json"

    def _config(self, temp_dir: str) -> dict:
        base = Path(temp_dir)
        return {
            "schedule": {"type": "daily", "time": "09:00"},
            "connector_config": str(self.project_dir / "sample_data" / "connector_config.json"),
            "rules": str(self.rules_path),
            "db": str(base / "scheduler.db"),
            "output_dir": str(base / "scheduler_output"),
            "analyze_images": False,
            "max_retries": 3,
        }

    def _campaigns(self) -> list[dict]:
        return [
            {
                "campaign_id": "campaign-new",
                "title": "테스트 홈트 밴드",
                "description": "가벼운 탄성\n초보자용",
                "images": [],
                "link": "https://example.com/new",
            }
        ]

    def test_run_scheduler_once_processes_new_campaigns_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config = self._config(temp_dir)

            result = run_scheduler_once(config, collector_provider=self._campaigns)
            latest = latest_scheduler_log(config["db"])

            with closing(sqlite3.connect(config["db"])) as connection:
                generated = connection.execute("SELECT COUNT(*) FROM generated_posts").fetchone()[0]
                campaigns = connection.execute("SELECT COUNT(*) FROM collected_campaigns").fetchone()[0]

        self.assertEqual(result["new_campaigns"], 1)
        self.assertEqual(result["generated_posts"], 1)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(generated, 1)
        self.assertEqual(campaigns, 1)
        self.assertEqual(latest["status"], "success")
        self.assertEqual(latest["processed_count"], 1)

    def test_scheduler_skips_already_processed_campaign(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config = self._config(temp_dir)
            db_path = Path(config["db"])
            with closing(sqlite3.connect(db_path)) as connection:
                with connection:
                    save_campaign(connection, self._campaigns()[0], pipeline_run_id="existing-run")

            result = run_scheduler_once(config, collector_provider=self._campaigns)

        self.assertEqual(result["new_campaigns"], 0)
        self.assertEqual(result["generated_posts"], 0)
        self.assertEqual(result["failed"], 0)

    def test_scheduler_retries_failed_campaign(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config = self._config(temp_dir)
            config["max_retries"] = 3
            bad_campaign = {
                "campaign_id": "bad-campaign",
                "title": "",
                "description": "",
                "images": [],
                "link": "https://example.com/bad",
            }

            result = run_scheduler_once(config, collector_provider=lambda: [bad_campaign])
            latest = latest_scheduler_log(config["db"])

        self.assertEqual(result["new_campaigns"], 1)
        self.assertEqual(result["generated_posts"], 0)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["campaign_results"][0]["attempts"], 3)
        self.assertEqual(latest["status"], "partial_failed")

    def test_schedule_helpers_support_daily_weekly_and_cron(self) -> None:
        self.assertEqual(schedule_to_cron({"type": "daily", "time": "09:30"}), "30 9 * * *")
        self.assertEqual(
            schedule_to_cron({"type": "weekly", "day_of_week": "mon", "time": "08:15"}),
            "15 8 * * 1",
        )
        self.assertEqual(schedule_to_cron({"type": "cron", "expression": "0 7 * * *"}), "0 7 * * *")
        self.assertIn("--run-now", cron_line({"type": "daily", "time": "09:00"}, "python", "scheduler.py", "config.json"))
        self.assertIn(
            "schtasks",
            windows_task_command(
                {"type": "daily", "time": "09:00"},
                "python",
                "scheduler.py",
                "config.json",
            ),
        )


if __name__ == "__main__":
    unittest.main()

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from production_audit import (
    calculate_score,
    check_environment,
    recommendations,
    run_production_audit,
    sqlite_integrity,
)


class ProductionAuditTest(unittest.TestCase):
    def setUp(self) -> None:
        self.project_dir = Path(__file__).resolve().parents[1]
        self.rules_path = self.project_dir / "result" / "blog_rules.json"
        self.scheduler_config = self.project_dir / "sample_data" / "scheduler_config.json"

    def test_run_audit_writes_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "audit.db"
            output_path = Path(temp_dir) / "production_report.json"

            report = run_production_audit(
                db_path=db_path,
                rules_path=self.rules_path,
                scheduler_config_path=self.scheduler_config,
                output_path=output_path,
            )
            saved = json.loads(output_path.read_text(encoding="utf-8"))

        self.assertEqual(saved["report_id"], report["report_id"])
        self.assertIn("operational_readiness_score", report)
        self.assertEqual(len(report["checks"]), 15)
        self.assertTrue(any(check["name"] == "SQLite 무결성 검사" for check in report["checks"]))

    def test_sqlite_integrity_warns_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            result = sqlite_integrity(Path(temp_dir) / "missing.db")
        self.assertEqual(result["status"], "warn")

    def test_environment_check_warns_when_missing(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            result = check_environment()
        self.assertEqual(result["status"], "warn")
        self.assertIn("OPENAI_API_KEY", result["details"]["missing"])

    def test_score_and_recommendations(self) -> None:
        checks = [
            {"name": "A", "status": "pass", "message": "ok"},
            {"name": "B", "status": "warn", "message": "check"},
            {"name": "C", "status": "fail", "message": "broken"},
        ]
        self.assertEqual(calculate_score(checks), 53)
        items = recommendations(checks)
        self.assertTrue(any("[필수]" in item for item in items))
        self.assertTrue(any("[권장]" in item for item in items))


if __name__ == "__main__":
    unittest.main()

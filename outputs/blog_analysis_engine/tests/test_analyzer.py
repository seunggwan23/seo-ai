import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from blog_analyzer import analyze, prepare_dataframe, save_analysis, write_rules


PROJECT_DIR = Path(__file__).resolve().parents[1]


class BlogAnalyzerTest(unittest.TestCase):
    def setUp(self) -> None:
        sample_dir = PROJECT_DIR / "sample_data"
        self.posts = prepare_dataframe(sample_dir / "posts.json", sample_dir / "views.json")

    def test_analysis_extracts_rules(self) -> None:
        rules = analyze(self.posts)
        self.assertEqual(rules["metadata"]["post_count"], 8)
        self.assertEqual(rules["metadata"]["top_post_count"], 2)
        self.assertTrue(rules["seo_rules"]["priority_keywords"])
        self.assertEqual(
            rules["analysis_details"]["top_posts"][0]["post_id"],
            "post-002",
        )

    def test_analysis_is_saved_to_sqlite_and_json(self) -> None:
        rules = analyze(self.posts)
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "analysis.db"
            json_path = Path(temp_dir) / "rules.json"
            run_id = save_analysis(db_path, self.posts, rules)
            write_rules(json_path, rules, run_id)
            with closing(sqlite3.connect(db_path)) as connection:
                saved_posts = connection.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
                saved_runs = connection.execute("SELECT COUNT(*) FROM analysis_runs").fetchone()[0]
            exported = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(saved_posts, 8)
        self.assertEqual(saved_runs, 1)
        self.assertEqual(exported["run_id"], run_id)


if __name__ == "__main__":
    unittest.main()

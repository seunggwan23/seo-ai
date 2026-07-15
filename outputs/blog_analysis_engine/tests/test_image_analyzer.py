import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from image_analyzer import analysis_to_product_fields, analyze_images


class ImageAnalyzerTest(unittest.TestCase):
    def test_analyze_images_saves_contract_and_sqlite(self) -> None:
        fake = {
            "product_type": "러닝조끼",
            "features": ["앞쪽 수납 공간", "길이 조절 스트랩"],
            "materials": ["메시 소재"],
            "colors": ["주황색"],
            "usage_scenarios": ["장거리 러닝"],
            "selling_points": ["가벼운 착용감"],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            image = temp / "vest.jpg"
            image.write_bytes(b"fake-jpg")
            db_path = temp / "analysis.db"
            output = temp / "image_analysis.json"
            result = analyze_images([image], db_path, output, "campaign-1", provider=lambda _: fake)
            exported = json.loads(output.read_text(encoding="utf-8"))
            with closing(sqlite3.connect(db_path)) as connection:
                count = connection.execute("SELECT COUNT(*) FROM image_analyses").fetchone()[0]
        self.assertEqual(exported, result)
        self.assertEqual(count, 1)
        self.assertEqual(set(result), {"product_type", "features", "materials", "colors", "usage_scenarios", "selling_points"})

    def test_analysis_maps_to_writer_fields(self) -> None:
        fields = analysis_to_product_fields({"product_type": "덤벨", "features": ["그립"], "selling_points": ["보관 편의"]})
        self.assertEqual(fields["category"], "덤벨")
        self.assertEqual(fields["pros"], ["보관 편의"])


if __name__ == "__main__":
    unittest.main()

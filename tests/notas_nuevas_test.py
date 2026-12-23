"""23 dic: agregar a una edición una nota redactada a mano (Banxico)."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.repair_edition import RepairError, apply_patch

NUEVA = {"item_id": "ba0c0922026a", "titulo": "T", "que_paso": "Pasó.", "por_que_importa": "Importa.",
         "senal": "media", "url": "https://www.banxico.org.mx/x", "source": "Banco de México",
         "published": "2026-08-28", "resumen": "Resumen <b>.", "puntaje": 80}


class NotasNuevas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.day = Path(self.tmp.name) / "2026-12-25"
        self.day.mkdir()
        (self.day / "summary.json").write_text(json.dumps({
            "executive_summary": "x", "total_items_analyzed": 2, "edition": {"titular": "A", "notas": [{"item_id": "a"}]},
            "categories": {"news": {"count": 2}}}))
        (self.day / "news.json").write_text(json.dumps({"total_items": 2, "items": [
            {"id": "a", "importance_score": 90}, {"id": "b", "importance_score": 50}]}))

    def tearDown(self):
        self.tmp.cleanup()

    def test_agrega_una_sola_vez(self):
        patch = {"date": "2026-12-25", "motivo": "m", "notas_nuevas": [NUEVA]}
        apply_patch(patch, self.day)
        self.assertTrue(apply_patch(patch, self.day).get("sin_cambios"))
        s = json.loads((self.day / "summary.json").read_text())
        n = json.loads((self.day / "news.json").read_text())
        self.assertEqual([x["item_id"] for x in s["edition"]["notas"]], ["a", "ba0c0922026a"])
        self.assertEqual([x["id"] for x in n["items"]], ["a", "ba0c0922026a", "b"])
        self.assertEqual((n["total_items"], s["categories"]["news"]["count"], s["total_items_analyzed"]), (3, 3, 3))
        self.assertIn("&lt;b&gt;", n["items"][1]["summary_html"])

    def test_rechaza_incompleta(self):
        with self.assertRaises(RepairError):
            apply_patch({"notas_nuevas": [{**NUEVA, "resumen": ""}]}, self.day)


if __name__ == "__main__":
    unittest.main()

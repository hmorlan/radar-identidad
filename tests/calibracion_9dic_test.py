"""9 dic: cursivas crudas en las notas, frases internas nuevas y avisos de lint."""
import json
import tempfile
import unittest
from pathlib import Path

from generators.json_generator import JSONGenerator, _quitar_frases_internas
from scripts.lint_edicion import lint


class Calibracion9DicTest(unittest.TestCase):
    def test_notas_sin_asteriscos(self):
        ed = JSONGenerator._sanitize_edition({"notas": [{
            "senal": "alta", "item_id": "a1", "url": "https://x.example/a",
            "que_paso": "Una campaña de *indirect prompt injection* y **9.000** *seeds*.",
            "por_que_importa": "El *token introspection* falla."}]})
        n = ed["notas"][0]
        self.assertNotIn("*", n["que_paso"] + n["por_que_importa"])
        self.assertIn("indirect prompt injection", n["que_paso"])

    def test_frases_internas_nuevas(self):
        t = "Flanagan difunde su artículo. Es más divulgativa que informativa y por eso queda al final."
        self.assertEqual(_quitar_frases_internas(t), "Flanagan difunde su artículo.")

    def _dia(self, resumen, que_paso="Hecho."):
        d = Path(tempfile.mkdtemp())
        (d / "summary.json").write_text(json.dumps({
            "executive_summary": resumen,
            "edition": {"notas": [{"item_id": "aaa111", "category": "news", "que_paso": que_paso}]},
        }), encoding="utf-8")
        return d

    def test_principal_no_titular(self):
        malo = "#### Lo principal\n[otro](/?date=2026-12-09&category=news#item-bbb222)\n#### Lo que cambia\n"
        bueno = "#### Lo principal\n[ok](/?date=2026-12-09&category=news#item-aaa111)\n#### Lo que cambia\n"
        self.assertIn("principal_no_titular", [h["tipo"] for h in lint(self._dia(malo))])
        self.assertNotIn("principal_no_titular", [h["tipo"] for h in lint(self._dia(bueno))])

    def test_markdown_crudo(self):
        tipos = [h["tipo"] for h in lint(self._dia("", "Una *cursiva* cruda."))]
        self.assertIn("markdown_crudo", tipos)


if __name__ == "__main__":
    unittest.main()

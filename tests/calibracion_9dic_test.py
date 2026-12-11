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


class ModoFusionadoTest(unittest.TestCase):
    def test_fusionado_lleva_correcciones_y_agrega_instrucciones(self):
        import asyncio
        from types import SimpleNamespace
        from unittest import mock

        from agents import edition_notes as en
        from tests.calibracion_4dic_test import _item

        nota = en.EditionNote(item_id="n1", category="news", title="T", que_paso="Pasó algo.",
                              por_que_importa="Importa.", senal="alta",
                              url="https://x.example/a", source="X", published="2026-12-09")
        nota.verificacion = "corregida"
        nota.nota_verificacion = "la fuente no dice X"
        ed = en.Edition(titular="T", notas=[nota])
        linked = {"n1": ("news", _item("n1", 90, url="https://x.example/a", content="x" * 100))}
        vistos = {}

        class Cli:
            async def call_with_thinking(self, messages, system, profile, caller, full_output_budget=False):
                vistos["system"], vistos["user"] = system, messages[0]["content"]
                return SimpleNamespace(content=json.dumps({"ajustes": []}))

        acc = SimpleNamespace(get_orchestration_prompt=lambda n, v: "prompt")
        with mock.patch.dict("os.environ", {"EDITION_FUSED": "1"}), \
                mock.patch.object(en, "enrich_full_text", mock.AsyncMock(return_value=1)):
            asyncio.run(en.final_edit(Cli(), acc, ed, {"executive_summary": "x"}, "2026-12-09",
                                      linked=linked, by_id=linked))
        self.assertIn("Modo fusionado", vistos["system"])
        self.assertIn("la fuente no dice X", vistos["user"])

    def test_descarte_por_enlace_se_registra(self):
        from agents import edition_notes as en
        texto = "Algo [a](/?date=2026-12-09&category=news#item-aaa)."
        resp = json.dumps({"ajustes": [{"campo": "executive_summary", "antes": texto, "despues": "Algo."}]})
        with self.assertLogs("agents.edition_notes", level="WARNING") as cm:
            self.assertEqual(en.parse_coherence(resp, {"executive_summary": texto}), [])
        self.assertIn("item-aaa", "\n".join(cm.output))


class Calibracion11DicTest(unittest.TestCase):
    def test_titulo_invertido(self):
        d = Path(tempfile.mkdtemp())
        (d / "summary.json").write_text(json.dumps({"executive_summary": "", "edition": {"notas": []}}), encoding="utf-8")
        (d / "news.json").write_text(json.dumps({"items": [{
            "id": "x1", "title": "Sri Lanka adelanta a enero el despliegue de su ID digital",
            "title_original": "Sri Lanka pushes interim digital ID rollout to January",
            "content": "moving back from the year-end target"}]}), encoding="utf-8")
        self.assertIn("titulo_invertido", [h["tipo"] for h in lint(d)])

    def test_frases_internas_11dic(self):
        t = "Hilo de Flanagan. Solo había 7 candidatas y por eso hay seis."
        self.assertNotIn("candidatas", _quitar_frases_internas(t))

    def test_feed_vacio_no_es_falla(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("cf", "scripts/check_feeds.py")
        cf = importlib.util.module_from_spec(spec)
        import sys; sys.modules["cf"] = cf
        spec.loader.exec_module(cf)
        from datetime import datetime, timezone
        cf.fetch = lambda url, *a: (200, b'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>x</title></feed>', "")
        status, n, newest, err = cf.check_feed("https://example.org/feed")
        self.assertEqual(err, "")
        self.assertEqual(cf.verdict_for(status, n, newest, err, datetime.now(timezone.utc), 60), cf.INACTIVE)

    def test_nombres_de_fuente(self):
        from generators.source_names import display_source
        self.assertEqual(display_source("safedep.io"), "SafeDep")
        self.assertEqual(display_source("www.ofcom.org.uk"), "Ofcom")


class Paso5Test(unittest.TestCase):
    def _nota(self, i, senal="alta", que="Hecho.", cat="news"):
        from agents import edition_notes as en
        return en.EditionNote(item_id=i, category=cat, title=f"Título {i}", que_paso=que,
                              por_que_importa="x", senal=senal, url=f"https://x.example/{i}",
                              source="X", published="2026-12-11")

    def test_titular_por_cobertura(self):
        from agents import edition_notes as en
        from tests.calibracion_4dic_test import _item
        a, b, c = _item("a", 90, url="https://uno.example/a"), _item("b", 85, url="https://dos.example/b"), \
            _item("c", 95, url="https://tres.example/c")
        b.item.metadata = {"medios_distintos": 7}
        c.item.metadata = {"medios_distintos": 9}
        ed = en.Edition(titular="Título a", notas=[self._nota("a"), self._nota("b"),
                                                   self._nota("c", que="Seguimiento del 9 de diciembre: x")])
        en.choose_headline(ed, {"a": ("news", a), "b": ("news", b), "c": ("news", c)})
        self.assertEqual(ed.notas[0].item_id, "b")      # el seguimiento no abre
        self.assertEqual(ed.titular, "Título b")

    def test_zona_gris_sin_copias_ni_solo_titular(self):
        from agents import coverage_review as cr
        from tests.calibracion_4dic_test import _item
        x, y, z = _item("x", 60), _item("y", 60), _item("z", 60, title="Solo titular", content="Solo titular")
        y.item.metadata = {"copia_de": "x"}
        self.assertEqual([c.item.id for c in cr.candidatas_zona_gris([x, y, z])], ["x"])

    def test_marcar_grupos(self):
        from agents import coverage_review as cr
        from tests.calibracion_4dic_test import _item
        its = [_item("p", 80, url="https://a.example/1"), _item("q", 60, url="https://b.example/2"),
               _item("r", 50, url="https://c.example/3")]
        grupos = cr.marcar_grupos(its, [["q", "p", "r"]])
        self.assertEqual(grupos[0][0], "p")
        self.assertEqual(its[1].item.metadata["copia_de"], "p")
        self.assertEqual(its[0].item.metadata["medios_distintos"], 3)

    def test_rescate_identidad_cve(self):
        from types import SimpleNamespace
        from agents.analyzers.news_analyzer import rescue_identity_cves
        a = SimpleNamespace(id="a", title="December Patch Tuesday report", content="CVE-2026-20961 in Entra Connect lets ...")
        b = SimpleNamespace(id="b", title="Malware", content="CVE-2026-1 in a router")
        self.assertEqual([i.id for i in rescue_identity_cves([a, b], [])], ["a"])

    def test_freshness_exige_entidad(self):
        from agents.staleness_checker import _title_entities
        self.assertFalse(_title_entities("HashiCorp confirms Terraform cloud breach")
                         & _title_entities("Woolworths confirms data breach"))

"""13 dic: lugar fijo para Latinoamérica en las notas de la edición."""
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from agents import edition_notes as en
from generators.region import is_latinoamerica


def _a(i, score, title="t", url="https://example.com/x", country=None, source="Medio"):
    meta = {"country": country} if country else {}
    return SimpleNamespace(
        item=SimpleNamespace(id=i, url=url, source=source, title=title, metadata=meta, content="c" * 300,
                             published="2026-12-11T00:00:00", author="", source_type="rss"),
        importance_score=score, reasoning="r", summary="s", titulo=title, continuation=None,
    )


def _nota(i, senal, title="Nota"):
    return en.EditionNote(item_id=i, category="news", title=title, que_paso="Pasó algo.",
                          por_que_importa="Importa.", senal=senal, url=f"https://example.com/{i}",
                          source="Medio", published="2026-12-11")


def _raw(i, title="Reglas de Open Banking de la CNBV"):
    return {"id": i, "titulo": title, "que_paso": "La CNBV publicó reglas.",
            "por_que_importa": "Cambia el consentimiento.", "pregunta_de_fondo": None, "senal": "media"}


class RegionTest(unittest.TestCase):
    def test_espana_no_cuenta(self):
        self.assertFalse(is_latinoamerica({"url": "https://elpais.com/x", "source": "El País",
                                           "title": "La AEPD multa a un banco en España"}))
        self.assertFalse(is_latinoamerica({"url": "https://www.incibe.es/x", "title": "Aviso"}))
        self.assertTrue(is_latinoamerica({"url": "https://www.cnbv.gob.mx/x", "title": "Open Banking"}))
        self.assertTrue(is_latinoamerica({"url": "https://example.com", "title": "Fraude en Colombia"}))

    def test_pais_del_recolector_decide(self):
        self.assertTrue(en._es_latinoamerica(_a("a", 74, country="MX")))
        self.assertFalse(en._es_latinoamerica(_a("b", 74, title="Fraude en México", country="ES")))
        self.assertFalse(en._es_latinoamerica(_a("c", 78, country="HK")))


class ReservaTest(unittest.TestCase):
    def test_elige_la_mejor_sobre_el_umbral(self):
        cands = [("news", _a("x", 90)), ("news", _a("mx", 74, country="MX")),
                 ("news", _a("cl", 72, country="CL")), ("news", _a("ar", 65, country="AR"))]
        self.assertEqual(en.latam_reserve(cands).item.id, "mx")
        self.assertIsNone(en.latam_reserve([("news", _a("ar", 69, country="AR"))]))
        self.assertIsNone(en.latam_reserve([("research", _a("p", 90, title="Estudio en México"))]))

    def test_collect_candidates_trae_la_reserva(self):
        top = [_a(f"t{i}", 90 - i) for i in range(10)]
        otras = [_a(f"hk{i}", 80, country="HK") for i in range(4)]
        mx = _a("mx", 74, country="MX")
        news = SimpleNamespace(top_items=top, all_items=top + otras + [mx])
        with mock.patch.object(en, "_is_regional_or_watched", lambda a: a.item.id != "mx" and
                               (a.item.metadata or {}).get("country") is not None):
            ids = [a.item.id for _, a in en.collect_candidates({"news": news})]
        self.assertIn("mx", ids)


class OpcionesTest(unittest.TestCase):
    def test_hasta_tres_opciones_y_el_redactor_elige(self):
        cands = [("news", _a(f"mx{i}", 90 - i, country="MX")) for i in range(5)]
        self.assertEqual([a.item.id for a in en.latam_reserves(cands)], ["mx0", "mx1", "mx2"])
        notas = [_nota("a1", "alta")]
        by_id = {"a1": ("news", _a("a1", 80)), **{a.item.id: ("news", a) for _, a in cands}}
        ed = en.Edition(notas=notas)
        self.assertTrue(en.apply_latam_slot(ed, json.dumps({"notas": [], "nota_reserva": _raw("mx2")}),
                                            ["mx0", "mx1", "mx2"], by_id, 8))
        ed = en.Edition(notas=[_nota("a1", "alta")])
        self.assertFalse(en.apply_latam_slot(ed, json.dumps({"notas": [], "nota_reserva": _raw("mx4")}),
                                             ["mx0", "mx1", "mx2"], by_id, 8))


class LugarFijoTest(unittest.TestCase):
    def _by_id(self, notas, extra=()):
        d = {n.item_id: ("news", _a(n.item_id, 80 if n.senal == "alta" else 60)) for n in notas}
        d["n_baja"] = ("news", _a("n_baja", 55))
        for a in extra:
            d[a.item.id] = ("news", a)
        return d

    def test_reemplaza_la_media_mas_baja_nunca_la_principal(self):
        notas = [_nota("p", "media"), _nota("a1", "alta"), _nota("m1", "media"), _nota("m2", "media")]
        by_id = self._by_id(notas, [_a("mx", 74, country="MX", url="https://www.cnbv.gob.mx/x")])
        by_id["m2"] = ("news", _a("m2", 52))
        ed = en.Edition(notas=notas)
        content = json.dumps({"notas": [], "nota_reserva": _raw("mx")})
        self.assertTrue(en.apply_latam_slot(ed, content, "mx", by_id, max_notes=4))
        ids = [n.item_id for n in ed.notas]
        self.assertEqual(ids, ["p", "a1", "m1", "mx"])

    def test_si_hay_espacio_agrega(self):
        notas = [_nota("a1", "alta")]
        by_id = self._by_id(notas, [_a("mx", 74, country="MX")])
        ed = en.Edition(notas=notas)
        en.apply_latam_slot(ed, json.dumps({"notas": [], "nota_reserva": _raw("mx")}), "mx", by_id, 8)
        self.assertEqual([n.item_id for n in ed.notas], ["a1", "mx"])

    def test_no_entra_si_ya_hay_nota_de_la_region(self):
        notas = [_nota("a1", "alta"), _nota("co", "media", title="Fraude bancario en Colombia")]
        by_id = self._by_id(notas, [_a("mx", 74, country="MX")])
        ed = en.Edition(notas=list(notas))
        self.assertFalse(en.apply_latam_slot(ed, json.dumps({"notas": [], "nota_reserva": _raw("mx")}),
                                             "mx", by_id, 2))
        self.assertEqual([n.item_id for n in ed.notas], ["a1", "co"])

    def test_una_nota_de_espana_no_basta(self):
        notas = [_nota("a1", "alta"), _nota("es", "media", title="La AEPD sanciona en España")]
        notas[1].url = "https://www.aepd.es/x"
        by_id = self._by_id(notas, [_a("mx", 74, country="MX")])
        ed = en.Edition(notas=notas)
        self.assertTrue(en.apply_latam_slot(ed, json.dumps({"notas": [], "nota_reserva": _raw("mx")}),
                                            "mx", by_id, 2))
        self.assertEqual([n.item_id for n in ed.notas], ["a1", "mx"])

    def test_todas_altas_no_toca(self):
        notas = [_nota("a1", "alta"), _nota("a2", "alta")]
        by_id = self._by_id(notas, [_a("mx", 74, country="MX")])
        ed = en.Edition(notas=notas)
        self.assertFalse(en.apply_latam_slot(ed, json.dumps({"notas": [], "nota_reserva": _raw("mx")}),
                                             "mx", by_id, 2))

    def test_reserva_invalida_o_de_otro_id(self):
        notas = [_nota("a1", "alta")]
        by_id = self._by_id(notas, [_a("mx", 74, country="MX")])
        ed = en.Edition(notas=notas)
        self.assertFalse(en.apply_latam_slot(ed, json.dumps({"notas": []}), "mx", by_id, 8))
        self.assertFalse(en.apply_latam_slot(ed, json.dumps({"notas": [], "nota_reserva": _raw("a1")}),
                                             "mx", by_id, 8))

    def test_interruptor(self):
        with mock.patch.dict(os.environ, {"LATAM_FIJO": "0"}):
            self.assertFalse(en.latam_fijo())


class BuildEditionPideReservaTest(unittest.TestCase):
    def test_task_line_pide_la_reserva(self):
        import asyncio
        mx = _a("mx", 74, country="MX")
        top = _a("t1", 90)
        news = SimpleNamespace(top_items=[top, mx], all_items=[top, mx])
        llamadas = []

        class Cliente:
            async def call_with_thinking(self, messages, **kw):
                llamadas.append(messages[0]["content"])
                return SimpleNamespace(content=json.dumps({"titular": "T", "notas": []}))

        prompts = SimpleNamespace(get_orchestration_prompt=lambda name, v: "instrucciones")
        with mock.patch.object(en, "enrich_full_text", mock.AsyncMock(return_value=0)):
            asyncio.run(en.build_edition(Cliente(), prompts, {"news": news}, "2026-12-11"))
        self.assertIn("nota_reserva", llamadas[0])
        self.assertIn("mx", llamadas[0])


if __name__ == "__main__":
    unittest.main()


class Arreglos14DicTest(unittest.TestCase):
    def test_vigencia_entra_desde_40_y_va_primero(self):
        from agents import coverage_review as cr
        def it(i, score, st="rss", title="t", content="x" * 300):
            a = _a(i, score, title=title)
            a.item.source_type = st
            a.item.content = content
            return a
        banxico = it("bx", 45, "empresa", "Nuevas reglas de Banxico contra fraudes",
                     "Las pantallas antifraude entran en vigor a partir del 14 de diciembre. " + "x" * 200)
        otra = it("o", 45, "empresa", "Otra nota de empresa", "Sin fechas. " + "x" * 200)
        alta = it("a", 70)
        ids = [c.item.id for c in cr.candidatas_zona_gris([alta, otra, banxico])]
        self.assertEqual(ids, ["bx", "a"])

    def test_frase_interna_nueva(self):
        from generators.json_generator import _quitar_frases_internas
        t = "Hubo una brecha. El contenido disponible solo contiene el titular de la nota."
        self.assertEqual(_quitar_frases_internas(t), "Hubo una brecha.")

    def test_consulta_de_respaldo_por_sitio(self):
        from agents.gatherers.regulator_sources import RegulatorSpec, names_subject
        spec = RegulatorSpec("GLOBAL", "ID Tech Wire", "", None, "site:idtechwire.com")
        self.assertTrue(names_subject("EU Council and Parliament Reach Provisional Deal", spec))
        cartera = RegulatorSpec("EU", "Cartera europea para empresas", "", None,
                                '"European Business Wallet" OR "EU Business Wallet" OR "Business Wallets"')
        self.assertTrue(names_subject("EU Reach Provisional Deal on European Business Wallets", cartera))


class RetirarNotaTest(unittest.TestCase):
    def test_retira_y_es_idempotente(self):
        import tempfile
        from pathlib import Path
        from scripts import repair_edition as re_
        with tempfile.TemporaryDirectory() as t:
            day = Path(t) / "2026-12-16"
            day.mkdir()
            s = {"executive_summary": "x", "edition": {"titular": "T", "notas": [
                {"item_id": "a", "title": "A"}, {"item_id": "b", "title": "B"}]}}
            (day / "summary.json").write_text(json.dumps(s))
            patch = {"notas_retiradas": ["b"], "aviso": "a", "cambios": ["c"]}
            re_.apply_patch(patch, day)
            out = json.loads((day / "summary.json").read_text())
            self.assertEqual([n["item_id"] for n in out["edition"]["notas"]], ["a"])
            self.assertEqual(out["reparaciones"][-1]["notas_retiradas"], ["b"])
            self.assertTrue(re_.apply_patch(patch, day).get("sin_cambios"))

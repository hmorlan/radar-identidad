"""23 dic: reglas de código por los S1 y S2 de la edición."""
import asyncio
import json
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from agents import edition_notes as en
from agents.continuity.entities import huellas, nota_mas_reciente
from agents.coverage_review import resumen_solo_titular
from agents.gatherers.link_follower import LinkFollower
from agents.gatherers.regulator_sources import RegulatorSpec, search_url
from agents.gatherers.research_gatherer import ResearchGatherer
from generators.region import _bullet, is_latam, is_latinoamerica


class IETF(unittest.TestCase):
    def _g(self, *estados):
        g = ResearchGatherer.__new__(ResearchGatherer)
        g._ietf_docs = {"draft-x-y": {"group": "/api/v1/group/group/2404/",
                                      "states": [f"/api/v1/doc/state/{e}/" for e in estados]}}
        return g

    def test_adoptado_candidato_e_individual(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"acronym": "wimse"}
        with mock.patch("agents.gatherers.research_gatherer.requests.get", return_value=resp):
            self.assertEqual(self._g(1, 36)._ietf_grupo("draft-x-y"), "WIMSE")
            self.assertEqual(self._g(1, 35)._ietf_grupo("draft-x-y"), "")
            self.assertEqual(self._g(1)._ietf_grupo("draft-x-y"), "")
            self.assertEqual(self._g(1, 36)._ietf_grupo("draft-otro"), "")


class Enlaces(unittest.TestCase):
    def _run(self, html):
        from datetime import datetime
        lf = LinkFollower()
        resp = mock.Mock(status_code=200, content=html.encode(), url="https://m.example/a")
        post = NS(content="https://m.example/a", source_type="bluesky", url="u", author="a")
        with mock.patch("agents.gatherers.link_follower.requests.get", return_value=resp), \
                mock.patch.object(lf, "extract_urls", return_value=["https://m.example/a"]):
            return asyncio.run(lf.process_social_posts([post], datetime(2026, 12, 21), datetime(2026, 12, 23)))

    HTML = "<html><head><title>T</title>%s</head><body><article>" + "texto " * 80 + "</article></body></html>"

    def test_viejo_sin_fecha_y_nuevo(self):
        meta = '<meta property="article:published_time" content="%s">'
        self.assertEqual(self._run(self.HTML % (meta % "2026-06-01T17:03:36.000Z")), [])
        self.assertEqual(self._run(self.HTML % ""), [])
        out = self._run(self.HTML % (meta % "2026-12-22T10:00:00Z"))
        self.assertEqual([a.published[:10] for a in out], ["2026-12-22"])


class Region(unittest.TestCase):
    def test_dominio_co(self):
        self.assertFalse(is_latinoamerica({"url": "https://www.404media.co/x", "title": "Meta AI"}))
        self.assertFalse(is_latam({"url": "https://www.404media.co/x", "title": "Meta AI"}))
        self.assertTrue(is_latinoamerica({"url": "https://www.sic.gov.co/x", "title": "Datos"}))
        self.assertTrue(is_latinoamerica({"url": "https://www.portafolio.co/x", "source": "Portafolio"}))

    def test_vineta_no_repite_el_medio(self):
        b = _bullet({"item_id": "a1", "source": "Expansión", "url": "https://expansion.mx/x", "title": "SAT en México",
                     "que_paso": "Expansión repasa el ataque de hace casi un año contra el SAT. Más."}, "2026-12-23")
        self.assertNotIn("Según Expansión", b)
        self.assertIn("[Expansión repasa", b)


class Contexto(unittest.TestCase):
    def test_no_repite_lo_que_ya_esta_en_el_resumen(self):
        ed = NS(notas=[], ajustes=[])
        raw = [{"id": i, "que_paso": "Según el medio, pasó algo relevante con las credenciales.",
                "pregunta": "¿Quién verifica la identidad?"} for i in ("aa11", "bb22")]
        derived = {"executive_summary": "- [x](/?date=2026-12-23&category=news#item-aa11).\n\n#### Qué vigilar\nAlgo."}
        ctx = [NS(item=NS(id=i)) for i in ("aa11", "bb22")]
        n = en.apply_contexto(ed, json.dumps({"notas": [], "contexto": raw}), ctx, derived, "2026-12-23")
        self.assertEqual(n, 1)
        self.assertNotIn("aa11", ed.ajustes[0]["despues"])


class Consultas(unittest.TestCase):
    def test_sin_parentesis_anidados(self):
        def q(query):
            return search_url(RegulatorSpec(country="BR", name="Pix en prensa", site="", query=query), 2)
        self.assertIn("?q=Pix%20%28golpe", q("Pix (golpe OR MED)"))
        self.assertIn("?q=%28A%20OR%20B%29", q("A OR B"))


class SoloTitular(unittest.TestCase):
    def test_regulador(self):
        t = "Proyecto de Ley que modifica Ley N°20.009. Sebastián Claro, Vicepresidente"
        a = NS(item=NS(source_type="regulator", content=t + " Banco", title=t, source="B",
                       metadata={"regulator": "Banco Central de Chile"}), titulo="", summary="publicó un proyecto")
        b = NS(item=NS(source_type="regulator", content="x " * 300, title=t, source="B", metadata={}), titulo="",
               summary="igual")
        self.assertEqual(resumen_solo_titular({"news": NS(all_items=[a, b], top_items=[a])}), 1)
        self.assertEqual(a.summary, f"Publicación de Banco Central de Chile: «{t}».")
        self.assertEqual(b.summary, "igual")


class Seguimiento(unittest.TestCase):
    NOTAS = [{"fecha": f, "item_id": i, "titulo": t, "huellas": huellas(t)} for f, i, t in (
        ("2026-12-21", "b1", "INCIBE-CERT alerta de una falla crítica en Keycloak"),
        ("2026-12-21", "b2", "PingAM: falla crítica de Ping Identity"))]

    def test_keycloak_apunta_a_la_nota_del_21(self):
        n = nota_mas_reciente("Critical Keycloak flaw reportedly exploited to hijack accounts",
                              "Vulnerabilidad de evasión de autenticación en Keycloak", "2026-12-18", self.NOTAS)
        self.assertEqual(n["item_id"], "b1")
        self.assertIsNone(nota_mas_reciente("Critical Citrix flaw", "Falla en Citrix", "2026-12-18", self.NOTAS))


if __name__ == "__main__":
    unittest.main()

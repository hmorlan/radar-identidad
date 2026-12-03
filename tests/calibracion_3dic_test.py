"""3 dic: lo que se quedó fuera (PQC, Muse, ICO) pasa a código."""
import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import yaml

from agents import coverage_review
from agents.staleness_checker import (
    MATERIAL_NEW_DEVELOPMENT_SIGNALS,
    OLD_ANCHOR_ENTITY_TERMS,
    StalenessChecker,
)


def _item(i, url, score, title="t"):
    return SimpleNamespace(
        item=SimpleNamespace(id=i, url=url, source=url, title=title, metadata={}, content="", published=""),
        importance_score=score, reasoning="r", summary="s", titulo=title,
    )


class EscalasTest(unittest.TestCase):
    def test_pqc_en_las_escalas(self):
        with open("config/prompts.yaml") as f:
            p = yaml.safe_load(f)
        news = p["analysis"]["news"]["batch_analysis"]
        research = p["analysis"]["research"]["batch_analysis"]
        for txt in (news, research):
            self.assertIn("ML-DSA", txt)
        self.assertIn("biometría", news)
        self.assertIn("CIRG", research)
        self.assertNotIn("- Bajo (0-39): criptografía, malware", research)


class FrescuraTest(unittest.TestCase):
    def _checker(self):
        tmp = tempfile.mkdtemp()
        return StalenessChecker(config_dir=tmp, target_date="2026-11-30", web_dir=tmp)

    def test_senales_en_espanol_y_token_no_es_gasto(self):
        self.assertIn("negocia", MATERIAL_NEW_DEVELOPMENT_SIGNALS)
        self.assertIn("advierte", MATERIAL_NEW_DEVELOPMENT_SIGNALS)
        self.assertEqual(OLD_ANCHOR_ENTITY_TERMS, set())

    def _run(self, state, verdict):
        c = self._checker()
        it = _item("muse", "https://infobae.com/x", 70, "Amazon y Meta negocian levantar el bloqueo a Muse")
        match = [{"date": "2026-11-27", "category": "news", "title": "Muse", "overlap_ratio": 0.6}]
        with mock.patch.object(c, "_find_old_anchor_matches", return_value=match), \
             mock.patch.object(c, "_old_anchor_candidate_state", return_value=state), \
             mock.patch.object(c, "_adjudicate_old_anchor", mock.AsyncMock(return_value=(verdict, "x"))):
            asyncio.run(c._process_old_anchors("news", [it], async_client=object()))
        return it

    def test_hecho_nuevo_no_se_topa(self):
        it = self._run("stale", False)
        self.assertEqual(it.importance_score, 70)
        self.assertNotIn("freshness", it.item.metadata)

    def test_si_el_editor_falla_se_respeta_la_heuristica(self):
        self.assertEqual(self._run("stale", None).importance_score, 55)
        self.assertEqual(self._run("ambiguous", None).importance_score, 70)

    def test_refrito_si_se_topa(self):
        self.assertEqual(self._run("ambiguous", True).importance_score, 55)


class CoberturaAmpliaTest(unittest.TestCase):
    def _items(self):
        medios = ["theverge.com", "securityweek.com", "csoonline.com", "eldiario.es", "wired.com", "theregister.com"]
        its = [_item(f"a{n}", f"https://{m}/x", 50 - n) for n, m in enumerate(medios)]
        its += [_item("b0", "https://foo.com/1", 40), _item("b1", "https://foo.com/2", 40),
                _item("b2", "https://bar.com/1", 30)]
        return its

    def test_solo_grupos_con_cinco_medios_y_puntaje_bajo(self):
        its = self._items()
        grupos = [[f"a{n}" for n in range(6)], ["b0", "b1", "b2"]]
        cands = coverage_review.grupos_candidatos(its, grupos)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0]["mejor"].item.id, "a0")
        its[0].importance_score = 65
        self.assertEqual(coverage_review.grupos_candidatos(its, grupos), [])

    def test_revisar_sube_la_mejor_y_pliega(self):
        its = self._items()

        class Cliente:
            def __init__(self):
                self.llamadas = []

            async def call_with_thinking(self, messages, system, profile, caller):
                self.llamadas.append((caller, profile))
                if caller.endswith("group"):
                    txt = '{"grupos": [{"hecho": "x", "ids": ["a0","a1","a2","a3","a4","a5"]}, {"hecho": "y", "ids": ["b0","b1","b2"]}]}'
                else:
                    txt = '```json\n{"grupos": [{"grupo": 1, "importance_score": 78, "reasoning": "PQC en firmas"}]}\n```'
                return SimpleNamespace(content=txt)

        cli = Cliente()
        grupos = asyncio.run(coverage_review.revisar(its, cli, quick_profile=1, deep_profile=3))
        self.assertEqual([c for c, _ in cli.llamadas], ["coverage_review.group", "coverage_review.rescore"])
        self.assertEqual([p for _, p in cli.llamadas], [1, 3])
        self.assertEqual(its[0].importance_score, 78)
        self.assertTrue(its[0].reasoning.startswith("[Cobertura amplia: 6 medios]"))
        self.assertEqual(grupos[0][0], "a0")
        self.assertEqual(len(grupos[0]), 6)

    def test_no_baja_puntajes_y_se_apaga(self):
        its = self._items()
        cands = coverage_review.grupos_candidatos(its, [[f"a{n}" for n in range(6)]])
        coverage_review.aplicar(cands, {"grupos": [{"grupo": 1, "importance_score": 20}]})
        self.assertEqual(its[0].importance_score, 50)
        with mock.patch.dict("os.environ", {"COVERAGE_REVIEW": "0"}):
            self.assertEqual(asyncio.run(coverage_review.revisar(its, object(), 1, 3)), [])


class FuentesTest(unittest.TestCase):
    def test_filtro_reconoce_pqc_certificados_y_edad(self):
        from agents.gatherers.identity_filter import matches
        for t in ("NSA urges immediate post-quantum migration", "Anthropic reveals AI-found attack on PQC",
                  "Apple to Distrust eMudhra Root Certificate November 30",
                  "Ofcom fines porn sites over age checks"):
            self.assertTrue(matches(t), t)
        self.assertFalse(matches("Quantum computing stocks rally"))

    def test_temas_de_la_segunda_ronda(self):
        from agents.gatherers.identity_filter import matches
        for t in ("Thousands of API keys leaked in public repos", "CFPB open banking rule delayed",
                  "Google enforces DMARC", "Condusef alerta sobre el call masking",
                  "Nuevo registro de líneas celulares", "North Korean IT workers got hired",
                  "Llave MX será obligatoria", "World ID orb banned",
                  "Chrome ships Device Bound Session Credentials", "Cameras adopt C2PA",
                  "AI browser prompt injection"):
            self.assertTrue(matches(t), t)
        for t in ("New eSIM plans launched", "Worldcoin traded at $0.24", "World Cup tickets on sale"):
            self.assertFalse(matches(t), t)

    def test_proveedor_por_ruta_no_tapa_unit42(self):
        from agents.gatherers.identity_filter import is_identity_vendor as v
        self.assertTrue(v("https://www.paloaltonetworks.com/blog/identity-security/pq/"))
        self.assertFalse(v("https://unit42.paloaltonetworks.com/x"))
        self.assertTrue(v("https://blog.cloudflare.com/pq-is-still-safe/"))


if __name__ == "__main__":
    unittest.main()

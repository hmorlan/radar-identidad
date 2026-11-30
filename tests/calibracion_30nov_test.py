"""30 nov: lo que la verificación corrigió a mano pasa a código."""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace

from agents.continuity.coordinator import ContinuityCoordinator
from agents.edition_notes import _clip_sentence, _solo_aviso
from agents.gatherers.identity_filter import is_ietf_admin_notice, is_identity_vendor, is_sponsored
from agents.gatherers.regulator_sources import CONSUMER_GUIDE_RE, canonical_url, is_social_url
from agents.same_story import exact_duplicate_groups
from generators.source_names import clean_author, display_source


def _a(iid, title, url):
    return SimpleNamespace(item=SimpleNamespace(id=iid, title=title, url=url))


class ContinuidadLunesTest(unittest.TestCase):
    def test_el_lunes_mira_la_edicion_del_viernes(self):
        with tempfile.TemporaryDirectory() as web:
            for fecha in ("2026-11-23", "2026-11-25", "2026-11-27"):
                d = os.path.join(web, "data", fecha)
                os.makedirs(d)
                items = [{"id": f"{fecha}-{i}", "title": f"t{i}"} for i in range(20)]
                with open(os.path.join(d, "news.json"), "w") as f:
                    json.dump({"items": items}, f)
                with open(os.path.join(d, "summary.json"), "w") as f:
                    json.dump({"edition": {"notas": [{"item_id": f"{fecha}-18"}]}}, f)
            c = ContinuityCoordinator(async_client=None, web_dir=web, target_date="2026-11-30",
                                      lookback_days=10)
            self.assertEqual(c._previous_editions(), ["2026-11-27", "2026-11-25", "2026-11-23"])
            ids = {h["id"] for h in c._load_historical_items()}
            self.assertIn("2026-11-27-0", ids)
            self.assertIn("2026-11-27-18", ids)      # fue nota, aunque esté fuera del top 15
            self.assertNotIn("2026-11-27-19", ids)


class SoloAvisoTest(unittest.TestCase):
    def test_avances_y_enlaces_cuentan_como_aviso(self):
        hn = ("Nearly 2B credentials exposed in a publicly accessible database\n\n"
              "https://www.expressvpn.com/research/2billion-credentials-exposed\n\n"
              "244 puntos y 131 comentarios en Hacker News.")
        self.assertTrue(_solo_aviso(hn, "Nearly 2B credentials exposed in a publicly accessible database"))
        teaser = ("pCloud has confirmed a cyberattack on its pCloud Pass password manager after users "
                  "reporting that unknown devices had connected to their accounts even with two-factor "
                  "authentication (2FA) enabled. [...]")
        self.assertTrue(_solo_aviso(teaser))
        self.assertTrue(_solo_aviso("Request for posting confirmation emailed to previous authors: " + "x " * 300))
        self.assertTrue(_solo_aviso("Request for IETF Last Call review by GENART Completed: Ready with Issues"))
        self.assertFalse(_solo_aviso("SAP has confirmed it is investigating a cybersecurity incident. " * 10))


class TextoCortadoTest(unittest.TestCase):
    def test_corta_en_la_ultima_oracion(self):
        texto = "Primera oración con cifras del 55%. " * 20 + "Una frase final que no cabe entera"
        out = _clip_sentence(texto, 300)
        self.assertTrue(out.endswith("."))
        self.assertLessEqual(len(out), 300)
        self.assertEqual(_clip_sentence("Corta.", 300), "Corta.")


class MecanicosTest(unittest.TestCase):
    def test_autores_fuentes_y_patrocinados(self):
        for a in ("SC Staff", "ID Tech Editorial Team", "Redacción CSL", "(System)", "Sponsored by Webz.io"):
            self.assertEqual(clean_author(a), "", a)
        self.assertEqual(clean_author("Staffan Persson"), "Staffan Persson")
        self.assertEqual(display_source("SCM feed for Latest", "https://www.scworld.com/brief/x"), "SC Media")
        self.assertEqual(display_source("RSS de noticias de tecnologia", "https://www.abc.es/x"), "ABC")
        self.assertEqual(display_source("Stories by Ana Pérez on Medium", "https://medium.com/x"), "Ana Pérez (Medium)")
        self.assertTrue(is_sponsored("Webz.io lanza APIs", "Sponsored by Webz.io"))
        self.assertTrue(is_sponsored("Know your customer", "", "By Kateryna Halkina, Senior Business Development Manager at X"))
        self.assertFalse(is_sponsored("Know your customer", "Chris Burt", "By Chris Burt. The bank said..."))
        self.assertTrue(is_identity_vendor("https://www.id.me/x"))
        self.assertTrue(is_identity_vendor("https://www.hopae.com/x"))
        self.assertTrue(is_ietf_admin_notice("draft-ietf-wimse", "Request for posting confirmation emailed to previous authors"))


class ListadoTest(unittest.TestCase):
    def test_duplicados_redes_y_guias(self):
        items = [_a("1", "Policía Cibernética alerta por estafa de WhatsApp que roba cuentas", "https://e.mx/n/amp/"),
                 _a("2", "Otra cosa distinta", "https://e.mx/n"),
                 _a("3", "🔴 Denuncia mujer presunto robo de 90 mil pesos en sucursal de BanCoppel en Tizayuca", "https://fb.com/a"),
                 _a("4", "MILENIO. . 🔴 Denuncia mujer presunto robo de 90 mil pesos en sucursal de BanCoppel en Tizayuca", "https://fb.com/b"),
                 _a("5", "Nada que ver con lo demás en esta lista", "https://z.com/q")]
        self.assertEqual(sorted(sorted(g) for g in exact_duplicate_groups(items)), [["1", "2"], ["3", "4"]])
        self.assertEqual(canonical_url("https://x.mx/amp/nota-1"), "https://x.mx/nota-1")
        self.assertTrue(is_social_url("https://www.facebook.com/MilenioDiario/posts/1"))
        self.assertTrue(CONSUMER_GUIDE_RE.search("Cómo evitar fraudes en el Buen Fin"))
        self.assertFalse(CONSUMER_GUIDE_RE.search("Policía Cibernética alerta por cinco tipos de estafas"))


class RevisionDeEnlacesTest(unittest.TestCase):
    def _lint(self, resumen, items):
        import importlib.util, pathlib
        spec = importlib.util.spec_from_file_location("lint_edicion", "scripts/lint_edicion.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as d:
            day = pathlib.Path(d) / "2026-11-27"
            day.mkdir()
            (day / "summary.json").write_text(json.dumps({"executive_summary": resumen}), encoding="utf-8")
            (day / "news.json").write_text(json.dumps({"items": items}), encoding="utf-8")
            return [f["tipo"] for f in mod.lint(day)]

    def test_atribucion_equivocada_y_correcta(self):
        items = [{"id": "2b5c2fb01058", "title": "Microsoft: China and North Korea adopt ARTEX", "source": "The Record"},
                 {"id": "aa11bb22cc33", "title": "404 Media on Meta Muse", "source": "404 Media"}]
        mal = "En redes, 404 Media describe ARTEX, que [crea varios agentes especializados](/?date=2026-11-27&category=news#item-2b5c2fb01058)."
        bien = "Según The Record, Microsoft dice que [ARTEX se integra](/?date=2026-11-27&category=news#item-2b5c2fb01058)."
        self.assertIn("atribucion_dudosa", self._lint(mal, items))
        self.assertNotIn("atribucion_dudosa", self._lint(bien, items))


class ResumenIETFTest(unittest.TestCase):
    def test_baja_el_resumen_del_borrador(self):
        from unittest import mock
        from agents.gatherers.research_gatherer import ResearchGatherer
        g = ResearchGatherer.__new__(ResearchGatherer)
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"abstract": "  This specification   describes SD-CWT. "}
        with mock.patch("agents.gatherers.research_gatherer.requests.get", return_value=resp) as get:
            self.assertEqual(g._ietf_abstract("https://datatracker.ietf.org/doc/draft-ietf-spice-sd-cwt-05/"),
                             "This specification describes SD-CWT.")
            self.assertIn("draft-ietf-spice-sd-cwt/", get.call_args[0][0])
            self.assertEqual(g._ietf_abstract("https://example.com/blog/post"), "")


if __name__ == "__main__":
    unittest.main()

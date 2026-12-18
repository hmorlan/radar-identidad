"""2 dic: lo que la verificación corrigió a mano pasa a código."""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace

from agents.continuity.entities import frecuencias, posible_seguimiento, previous_notes
from agents.edition_notes import apply_seguimiento_prefix, datos_obligatorios
from agents.gatherers.identity_filter import is_identity_vendor, is_sponsored
from agents.gatherers.regulator_sources import CONSUMER_GUIDE_RE
from agents.llm_client import BUDGET_TO_EFFORT, ThinkingLevel
from generators.region import ensure_latam_in_summary
from generators.source_names import display_source
from generators.themes import _similar, _tokens


class OpusXhighTest(unittest.TestCase):
    def test_opus_en_xhigh(self):
        self.assertEqual(BUDGET_TO_EFFORT[ThinkingLevel.DEEP], "xhigh")
        self.assertEqual(BUDGET_TO_EFFORT[ThinkingLevel.ULTRATHINK], "xhigh")


class SeguimientoPorNombresTest(unittest.TestCase):
    def test_idscan_y_nexus(self):
        with tempfile.TemporaryDirectory() as web:
            d = os.path.join(web, "data", "2026-11-25")
            os.makedirs(d)
            nota = {"item_id": "61fa563f522a", "category": "news",
                    "title": "Legisladores de EE. UU. presionan a proveedores de verificación de identidad tras la brecha de IDScan",
                    "que_paso": "La carta cita la brecha de IDScan de septiembre: más de 150 millones de personas."}
            with open(os.path.join(d, "summary.json"), "w") as f:
                json.dump({"edition": {"notas": [nota]}}, f)
            notas = previous_notes(web, "2026-12-02")
            hoy = ("Lawmakers press five identity verification companies. It went to the chief executives of "
                   "IDScan.net, Persona Identities, CLEAR, Intellicheck and ID.me after more than 150 million licenses.")
            otro = "Reino Unido investiga un ciberataque con IA contra su departamento de pensiones."
            df = frecuencias([hoy, otro])
            self.assertEqual(posible_seguimiento(hoy, "https://cyberscoop.com/x", notas, df)["item_id"], "61fa563f522a")
            self.assertIsNone(posible_seguimiento(otro, "https://x.com/y", notas, df))


class NotasTest(unittest.TestCase):
    def test_prefijo_y_datos_obligatorios(self):
        cont = SimpleNamespace(original_date="2026-11-27", original_title="Intent Token", continuation_type="new_development")
        a = SimpleNamespace(item=SimpleNamespace(metadata={}), continuation=cont)
        note = SimpleNamespace(item_id="i1", que_paso="Se publicó la versión 03.")
        apply_seguimiento_prefix(SimpleNamespace(notas=[note]), {"i1": ("research", a)})
        self.assertTrue(note.que_paso.startswith("Seguimiento del 27 de noviembre:"))
        texto = ("A flaw let updates steal API keys. Docker fixed the flaw in version 0.55.0 yesterday. "
                 "No attacks using it have been reported so far. The weather was nice.")
        out = datos_obligatorios(texto)
        self.assertEqual(len(out), 2)


class ResumenTest(unittest.TestCase):
    def test_toda_nota_en_el_resumen_con_medio_legible(self):
        notas = [{"item_id": "s1", "title": "Sanitas confirma accesos", "url": "https://www.abc.es/x",
                  "source": "RSS de noticias de tecnologia", "category": "news"},
                 {"item_id": "f1", "title": "La FCA publica buenas prácticas para agentes", "url": "https://www.fca.org.uk/x",
                  "source": "FCA (Reino Unido)", "category": "news"}]
        resumen = "#### Lo principal\nAlgo.\n\n#### Lo que cambia\n- Otra.\n\n#### Qué vigilar\nNada."
        out = ensure_latam_in_summary(resumen, notas, "2026-12-02")
        self.assertIn("**España**: según ABC, [Sanitas", out)
        self.assertLess(out.index("#item-f1"), out.index("#### Qué vigilar"))
        self.assertIn("#### Regulación, Latinoamérica y España", out)
        self.assertEqual(ensure_latam_in_summary(out, notas, "2026-12-02"), out)


class FiltrosTest(unittest.TestCase):
    def test_filtros_y_nombres(self):
        self.assertTrue(CONSUMER_GUIDE_RE.search("Cómo proteger tu cuenta de Mercado Libre"))
        self.assertTrue(is_sponsored("x", "", "Guest Post by Fraser Edwards, Chief Executive Officer of Authrty & Cheqd"))
        self.assertTrue(is_sponsored("x", "", "Join ID-Pal and Biometric Update for a live webinar on January 27"))
        self.assertTrue(is_identity_vendor("https://www.yoti.com/x"))
        self.assertEqual(display_source("cointelegraph.com", "https://cointelegraph.com/x"), "Cointelegraph")
        self.assertTrue(_similar(_tokens("Robo de credenciales y cuentas"), _tokens("Robo de cuentas y tokens")))
        self.assertFalse(_similar(_tokens("Agentes de IA con acceso delegado"), _tokens("Robo de credenciales y cuentas")))


if __name__ == "__main__":
    unittest.main()

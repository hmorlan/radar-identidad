"""7 dic: la edición se bloqueó y el editor final no corrió."""
import unittest

from agents.config import PromptAccessor, load_prompts
from agents.edition_notes import _clip_sentence
from generators.json_generator import _quitar_frases_internas


class PromptRealTest(unittest.TestCase):
    def test_editor_final_con_el_lector_real(self):
        # El test del 4 dic usaba un lector falso; el real descartaba el campo.
        from agents.edition_notes import _prompt
        acc = PromptAccessor(load_prompts("./config"))
        for tipo in ("edition_notes", "edition_fact_check", "edition_coherence", "edition_editor"):
            texto = _prompt(acc, tipo, "2026-12-07", 8)
            self.assertTrue(texto and len(texto) > 200, tipo)


class RecorteTest(unittest.TestCase):
    def test_frase_larga_final_se_corta_en_clausula_con_punto(self):
        texto = ("Primera oración corta. " * 3 + "Una frase larguísima que " + "sigue, y sigue, " * 60 + "sin cerrar")
        out = _clip_sentence(texto, 900)
        self.assertTrue(out.endswith("."), out[-40:])
        self.assertNotIn("…", out)
        self.assertGreater(len(out), 675)

    def test_oracion_completa_si_no_hay_clausula_tardia(self):
        texto = "Primera oración bastante larga con datos. " * 10 + "Cola sin comas " * 80
        out = _clip_sentence(texto, 900)
        self.assertTrue(out.endswith("datos."))


class FrasesInternasTest(unittest.TestCase):
    def test_quita_la_frase_y_deja_el_resto(self):
        t = "Condusef alertó sobre cuatro empresas falsas. El texto disponible solo contiene el título."
        self.assertEqual(_quitar_frases_internas(t), "Condusef alertó sobre cuatro empresas falsas.")
        self.assertEqual(_quitar_frases_internas("Nada que quitar."), "Nada que quitar.")


if __name__ == "__main__":
    unittest.main()

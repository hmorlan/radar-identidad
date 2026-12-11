"""4 dic: editor final con fuentes completas, zona gris y abreviaturas."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import yaml

from agents import coverage_review, edition_notes as en
from agents.staleness_checker import split_sentences


def _item(i, score, title="t", url="https://example.com/x", content="c" * 200):
    return SimpleNamespace(
        item=SimpleNamespace(id=i, url=url, source="Medio", title=title, metadata={}, content=content,
                             published="2026-12-03T00:00:00", author=""),
        importance_score=score, reasoning="r", summary="s", titulo=title, continuation=None,
    )


class AbreviaturasTest(unittest.TestCase):
    def test_no_parte_en_ee_uu(self):
        partes = split_sentences("Legisladores de la Cámara y el Senado de EE. UU. pidieron cambios. La NSA respondió.")
        self.assertEqual(len(partes), 2)
        self.assertTrue(partes[0].endswith("pidieron cambios."))

    def test_clip_no_corta_en_abreviatura(self):
        t = "La NSA de EE. UU. pidió migrar a criptografía poscuántica en redes clasificadas. " + "Otra frase larga " * 20
        out = en._clip_sentence(t, 120)
        self.assertTrue(out.endswith("clasificadas."), out)


class ZonaGrisTest(unittest.TestCase):
    def test_solo_sube_y_solo_la_franja(self):
        its = [_item("a", 55), _item("b", 72), _item("c", 80), _item("d", 30)]
        cands = coverage_review.candidatas_zona_gris(its)
        self.assertEqual([c.item.id for c in cands], ["b", "a"])
        n = coverage_review.aplicar_zona_gris(cands, {"subir": [
            {"id": "a", "importance_score": 82, "reasoning": "PQC en passkeys"},
            {"id": "b", "importance_score": 76},     # sube menos de 10: no cuenta
            {"id": "c", "importance_score": 99},     # fuera de la franja
        ]})
        self.assertEqual(n, 1)
        self.assertEqual(its[0].importance_score, 82)
        self.assertEqual(its[1].importance_score, 72)
        self.assertEqual(its[2].importance_score, 80)
        self.assertIn("Revisión editorial: 55 → 82", its[0].reasoning)

    def test_llamada_a_opus_y_apagado(self):
        its = [_item("a", 55)]

        class Cli:
            async def call_with_thinking(self, messages, system, profile, caller):
                self.args = (profile, caller)
                return SimpleNamespace(content='{"subir": [{"id": "a", "importance_score": 80}]}')

        cli = Cli()
        self.assertEqual(asyncio.run(coverage_review.revisar_zona_gris(its, cli, deep_profile=3)), 1)
        self.assertEqual(cli.args, (3, "zona_gris.rescore"))
        with mock.patch.dict("os.environ", {"ZONA_GRIS": "0"}):
            self.assertEqual(asyncio.run(coverage_review.revisar_zona_gris([_item("z", 55)], cli, 3)), 0)


class EditorFinalTest(unittest.TestCase):
    def _edition(self):
        nota = en.EditionNote(item_id="n1", category="news", title="La NSA pide migrar",
                              que_paso="La NSA, CISA y la ONCD pidieron migrar de inmediato.",
                              por_que_importa="Importa.", pregunta_de_fondo="", senal="alta",
                              url="https://therecord.media/x", source="The Record", published="2026-12-03")
        nota.verificacion = "verificada"
        return en.Edition(titular="La NSA pide migrar", notas=[nota])

    def test_prompt_existe(self):
        with open("config/prompts.yaml") as f:
            p = yaml.safe_load(f)
        self.assertIn("Lo principal", p["orchestration"]["edition_editor"])

    def test_aplica_a_notas_titular_y_resumenes(self):
        ed = self._edition()
        ed.ajustes = [{"campo": "executive_summary", "antes": "Hola", "despues": "Hola mundo"}]
        derived = {"executive_summary": "Hola. Ver [aviso](/?date=2026-12-04&category=news#item-n1)."}
        linked = {"n1": ("news", _item("n1", 90, url="https://therecord.media/x", content="x" * 100))}
        respuesta = {"ajustes": [
            {"campo": "nota:n1:que_paso", "antes": "La NSA, CISA y la ONCD pidieron",
             "despues": "La NSA pidió", "motivo": "1"},
            {"campo": "executive_summary", "antes": "Hola mundo.", "despues": "Hola, mundo.", "motivo": "7"},
        ]}

        class Cli:
            async def call_with_thinking(self, messages, system, profile, caller, full_output_budget=False):
                self.caller = caller
                return SimpleNamespace(content=json.dumps(respuesta, ensure_ascii=False))

        cli = Cli()
        acc = SimpleNamespace(get_orchestration_prompt=lambda n, v: "prompt")
        with mock.patch.object(en, "enrich_full_text", mock.AsyncMock(return_value=1)) as enr:
            out = asyncio.run(en.final_edit(cli, acc, ed, derived, "2026-12-04", linked=linked))
        self.assertTrue(enr.call_args.kwargs.get("force"))
        self.assertEqual(cli.caller, "orchestrator.edition_editor")
        self.assertEqual(out.notas[0].que_paso, "La NSA pidió migrar de inmediato.")
        self.assertEqual(out.notas[0].verificacion, "corregida")
        self.assertEqual(len(out.ajustes), 2)
        final = en.apply_edits(derived, out.ajustes)
        self.assertTrue(final["executive_summary"].startswith("Hola, mundo."))

    def test_apagado_y_falla_no_tumban(self):
        ed = self._edition()
        with mock.patch.dict("os.environ", {"EDITION_EDITOR": "0"}):
            self.assertIs(asyncio.run(en.final_edit(object(), None, ed, {}, "d", linked={"x": 1})), ed)

        class Roto:
            async def call_with_thinking(self, **kw):
                raise RuntimeError("x")

        acc = SimpleNamespace(get_orchestration_prompt=lambda n, v: "prompt")
        with mock.patch.object(en, "enrich_full_text", mock.AsyncMock(return_value=0)):
            out = asyncio.run(en.final_edit(Roto(), acc, ed, {}, "d",
                                            linked={"n1": ("news", _item("n1", 90))}))
        self.assertTrue(any("editor final" in d for d in out.degradations))
        self.assertIn("pidieron migrar", out.notas[0].que_paso)


if __name__ == "__main__":
    unittest.main()

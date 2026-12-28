"""28 dic: arreglos previos a la pausa del proyecto."""
import json
import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from unittest import mock

from agents import edition_notes as en
from agents.gatherers import regulator_sources as rs
from agents.gatherers.identity_filter import is_identity_vendor
from generators.json_generator import _quitar_frases_internas, _quitar_por_linea


class Recorte(unittest.TestCase):
    def test_la_correccion_del_verificador_no_se_pierde(self):
        largo = "La empresa publicó un parche para la primera falla. " * 18 + "También corrige CVE-2026-159120."
        self.assertGreater(len(largo), 900)
        nota = NS(item_id="a", title="T", que_paso="x", por_que_importa="y", pregunta_de_fondo=None, senal="alta",
                  verificacion="", nota_verificacion="")
        ed = NS(notas=[nota], descartadas=[])
        en.apply_fact_check(ed, json.dumps({"revisiones": [{"id": "a", "veredicto": "corregida", "que_paso": largo}]}))
        self.assertIn("CVE-2026-159120", ed.notas[0].que_paso)


class Internos(unittest.TestCase):
    def test_frases_reales(self):
        self.assertEqual(_quitar_frases_internas("La Policía alerta del SIM swapping. El contenido disponible es solo el titular."),
                         "La Policía alerta del SIM swapping.")
        self.assertEqual(_quitar_por_linea("Solo llegaron cinco candidatos, así que la lista no alcanza diez.\n- Hecho uno."),
                         "- Hecho uno.")
        enlace = "Un estudio [mide](/?date=2026-12-28&category=news#item-ab12) el costo."
        self.assertEqual(_quitar_frases_internas(enlace + " El lote contiene solo 7 entradas."), enlace)
        self.assertEqual(_quitar_frases_internas("Un atacante podría suplantar a otros; el texto está truncado en la parte final."),
                         "Un atacante podría suplantar a otros.")
        igual = "El tribunal ordenó un nuevo lote de pruebas. La ley entra en vigor en enero."
        self.assertEqual(_quitar_frases_internas(igual), igual)


class Excluidos(unittest.TestCase):
    def test_sitios(self):
        self.assertTrue(is_identity_vendor("https://shattered.io/x"))
        self.assertTrue(is_identity_vendor("https://www.beritajejaring.co.id/es/x"))
        self.assertFalse(is_identity_vendor("https://www.theregister.com/x"))


class Tope(unittest.TestCase):
    def test_las_copias_no_gastan_el_tope(self):
        titulos = ["BC informa vazamento de 471 mil chaves Pix da Neon Pagamentos",
                   "Neon Pagamentos: vazamento expõe 471 mil chaves Pix, diz BC",
                   "Vazamento de 471 mil chaves Pix atinge clientes da Neon Pagamentos",
                   "Banco Central prepara indicador de probabilidade de fraude no Pix em 2027",
                   "Ministério Público do Paraná confirma exposição de dados cadastrais do Pix"]
        cuando = datetime(2026, 12, 24, 12).timetuple()
        feed = NS(entries=[{"title": t, "link": f"https://m{i}.com.br/n", "published_parsed": cuando}
                           for i, t in enumerate(titulos)])
        spec = rs.RegulatorSpec(country="BR", name="Pix en prensa", site="", query='Pix ("Banco Central" OR golpe)')
        ses = mock.Mock()
        ses.get.return_value = mock.Mock(status_code=200, content=b"")
        with mock.patch.object(rs.feedparser, "parse", return_value=feed), \
                mock.patch.object(rs, "decode_google_news_url", side_effect=lambda u, s: u), \
                mock.patch.object(rs, "names_subject", return_value=True), mock.patch.object(rs, "_on_topic", return_value=True):
            out = rs.collect([spec], datetime(2026, 12, 23), datetime(2026, 12, 25), session=ses, pause=0, max_per_spec=3)
        self.assertEqual(len(out), 5)
        with mock.patch.object(rs, "misma_historia", return_value=False), \
                mock.patch.object(rs.feedparser, "parse", return_value=feed), \
                mock.patch.object(rs, "decode_google_news_url", side_effect=lambda u, s: u), \
                mock.patch.object(rs, "names_subject", return_value=True), mock.patch.object(rs, "_on_topic", return_value=True):
            antes = rs.collect([spec], datetime(2026, 12, 23), datetime(2026, 12, 25), session=ses, pause=0, max_per_spec=3)
        self.assertEqual(len(antes), 3)


if __name__ == "__main__":
    unittest.main()

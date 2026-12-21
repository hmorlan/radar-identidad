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


class Regresion16DicTest(unittest.TestCase):
    def test_brasil_cuenta(self):
        nota = _nota("bb", "media", title="19 extensiones de Firefox buscan robar credenciales de clientes corporativos de Banco do Brasil")
        nota.url = "https://thehackernews.com/x"
        self.assertTrue(en._nota_es_latinoamerica(nota, {}))

    def test_solo_titular_no_es_reserva(self):
        t = "Convocan en La Paz a un amparo colectivo contra el registro de líneas celulares"
        a = _a("lp", 74, title=t, country="MX")
        a.item.content = t
        self.assertEqual(en.latam_reserves([("news", a)]), [])

    def test_no_saca_una_nota_con_mas_puntaje(self):
        notas = [_nota("p", "alta"), _nota("en", "media", title="Emirates NBD")]
        by_id = {"p": ("news", _a("p", 90)), "en": ("news", _a("en", 80)),
                 "mx": ("news", _a("mx", 74, country="MX"))}
        ed = en.Edition(notas=notas)
        self.assertFalse(en.apply_latam_slot(ed, json.dumps({"notas": [], "nota_reserva": _raw("mx")}),
                                             ["mx"], by_id, 2))
        self.assertEqual([n.item_id for n in ed.notas], ["p", "en"])


class LoPrincipalTest(unittest.TestCase):
    def test_alinea_con_el_titular_y_conserva_el_anterior(self):
        from agents.edition_notes import apply_edits, align_principal
        es = ("#### Lo principal\nSegún The Register, [vCenter](/?date=2026-12-16&category=news#item-v) cayó.\n\n"
              "#### Lo que cambia\n- **Citrix**: algo.\n")
        nota = _nota("r", "alta", title="Redsys reconoce una intrusión")
        nota.que_paso = "Redsys confirmó una intrusión. Pudo robar datos de 500.000 tarjetas. Más detalle."
        ed = en.Edition(titular="Redsys", notas=[nota, _nota("v", "alta")])
        self.assertTrue(align_principal(ed, {"executive_summary": es}, "2026-12-16"))
        out = apply_edits({"executive_summary": es}, ed.ajustes)["executive_summary"]
        self.assertIn("#### Lo principal\n[Redsys reconoce una intrusión](/?date=2026-12-16&category=news#item-r). "
                      "Redsys confirmó una intrusión. Pudo robar datos de 500.000 tarjetas.\n\n#### Lo que cambia\n"
                      "- Según The Register, [vCenter]", out)
        self.assertIn("- **Citrix**", out)
        self.assertFalse(align_principal(ed, {"executive_summary": out}, "2026-12-16"))


class Arreglos16DicTest(unittest.TestCase):
    def test_rastreadores(self):
        from generators.json_generator import _safe_url
        self.assertEqual(_safe_url("https://oem.com.mx/x?fbclid=AbC&utm_source=fb&id=3"), "https://oem.com.mx/x?id=3")
        self.assertEqual(_safe_url("https://a.com/x"), "https://a.com/x")

    def test_oem(self):
        from generators.source_names import display_source
        self.assertEqual(display_source("El Sol de México", "https://oem.com.mx/elsudcaliforniano/local/x"),
                         "El Sudcaliforniano")
        self.assertEqual(display_source("El Sol de México", "https://oem.com.mx/elsoldetlaxcala/x"), "El Sol de Tlaxcala")
        self.assertEqual(display_source("El Sol de México", "https://oem.com.mx/elsoldemexico/x"), "El Sol de México")


class Rescates16DicTest(unittest.TestCase):
    def _it(self, i, title, content=""):
        return SimpleNamespace(id=i, title=title, content=content)

    def test_reglas_de_rescate(self):
        from agents.analyzers.news_analyzer import rescue_identity_cves
        hh = self._it("hh", "Phishing kit hijacks 2,800 Microsoft 365 accounts in automated attacks", "x")
        spei = self._it("sp", "¿Acepta transferencia?", "A partir de este martes 15 de diciembre, según el Banco de México (Banxico).")
        ruido = self._it("sw", "New China-linked spyware can outlast reboots",
                         "CVE-2026-1111 " + "y" * 400 + " the malware also steals OAuth tokens")
        cve = self._it("vc", "vCenter auth bypass", "CVE-2026-123903 lets attackers take the SSO directory")
        ids = [it.id for it in rescue_identity_cves([hh, spei, ruido, cve], [])]
        self.assertEqual(sorted(ids), ["hh", "sp", "vc"])

    def test_banxico_en_prensa_acepta_transferencias(self):
        from agents.gatherers.regulator_sources import RegulatorSpec, _on_topic
        spec = RegulatorSpec("MX", "Banxico en prensa", "", None, "Banxico")
        self.assertTrue(_on_topic("Banxico cambia las transferencias bancarias desde este 14 de diciembre", spec))
        self.assertFalse(_on_topic("Banxico recorta la tasa de interés", spec))
        otra = RegulatorSpec("MX", "Coppel", "", None, "Coppel")
        self.assertFalse(_on_topic("Coppel cambia las transferencias", otra))


class SeguimientosDeEntradasTest(unittest.TestCase):
    def _web(self, t):
        from pathlib import Path
        d = Path(t) / "data" / "2026-12-11"
        d.mkdir(parents=True)
        (d / "summary.json").write_text(json.dumps({
            "executive_summary": "- **IBC**: [reporta brecha](/?date=2026-12-11&category=news#item-ab1c).",
            "edition": {"notas": []}}))
        (d / "news.json").write_text(json.dumps({"items": [
            {"id": "ab1c", "title": "International Bancshares Corporation reporta brecha de datos", "url": "https://a/1",
             "summary": ""},
            {"id": "f5", "title": "Avisos de F5", "url": "https://a/2", "summary": "CVE-2026-1234 en BIG-IP"},
            {"id": "ml", "title": "Mercado Libre bloquea agentes", "url": "https://a/3", "summary": ""}]}))
        return t

    def test_entradas_visibles_por_nombre_y_todas_por_cve(self):
        import tempfile
        from agents.continuity.entities import previous_entries, posible_seguimiento
        with tempfile.TemporaryDirectory() as t:
            pool = previous_entries(self._web(t), "2026-12-16")
            self.assertEqual(len(pool), 3)
            ibc = posible_seguimiento("Atacante roba datos de un banco de Texas International Bancshares learned",
                                      "https://b/1", pool, {}, titulo="Atacante roba datos de un banco de Texas")
            self.assertEqual(ibc["item_id"], "ab1c")
            f5 = posible_seguimiento("Zero-day en F5: CVE-2026-1234", "https://b/2", pool, {}, titulo="Zero-day en F5")
            self.assertEqual(f5["item_id"], "f5")
            # «Mercado Libre» solo estaba en la lista, no en el resumen: no basta el nombre.
            self.assertIsNone(posible_seguimiento("Mercado Libre deberá explicar una deuda", "https://b/3", pool, {},
                                                  titulo="Mercado Libre deberá explicar una deuda"))

    def test_distintivos(self):
        from agents.continuity.entities import distintivos
        self.assertEqual(distintivos("Texas y Ofcom multan; FTC investiga"), set())
        self.assertEqual(distintivos("AU10TIX y HashiCorp, EVE Online"), {"au10tix", "hashicorp", "eve online"})


class Frescura18DicTest(unittest.TestCase):
    def test_microsoft_solo_no_es_el_mismo_hecho(self):
        from agents.staleness_checker import _ENTITY_GENERIC, _title_entities
        a = _title_entities("Approve one MFA prompt, and attackers could own your Microsoft 365 account in seconds")
        b = _title_entities("Microsoft advierte de una zero-day explotada en Exchange")
        self.assertEqual((a & b) - _ENTITY_GENERIC, set())
        c = _title_entities("HashiCorp confirma que la brecha afectó a clientes")
        d = _title_entities("HashiCorp suspende HCP Terraform")
        self.assertEqual((c & d) - _ENTITY_GENERIC, {"hashicorp"})


class ElContextoTest(unittest.TestCase):
    def _ctx(self):
        a = _a("c1", 60, title="Nvidia y Megaspeed")
        a.item.metadata = {"medios_distintos": 5}
        b = _a("c2", 55, title="Otra historia")
        b.item.metadata = {"medios_distintos": 4}
        return [a, b]

    def test_candidatas_por_medios(self):
        ctx = self._ctx()
        copia = _a("c3", 90); copia.item.metadata = {"medios_distintos": 6, "copia_de": "c1"}
        pocos = _a("c4", 90); pocos.item.metadata = {"medios_distintos": 2}
        news = SimpleNamespace(all_items=ctx + [copia, pocos], top_items=[])
        self.assertEqual([a.item.id for a in en.contexto_candidates({"news": news})], ["c1", "c2"])

    def test_seccion_antes_de_que_vigilar_y_valida(self):
        from agents.edition_notes import apply_edits
        es = "#### Lo principal\nX.\n\n#### Qué vigilar\n- Y."
        ed = en.Edition(notas=[_nota("c2", "media")])
        content = json.dumps({"notas": [], "contexto": [
            {"id": "c1", "que_paso": "Según Reuters, Megaspeed habría desviado GPU a clientes sin verificar su identidad.",
             "pregunta": "¿Quién verifica a quién renta el cómputo?"},
            {"id": "c2", "que_paso": "Según X, es nota y no debe entrar aquí.", "pregunta": "¿Por qué no?"},
            {"id": "zz", "que_paso": "Según Y, no es candidata y no debe entrar aquí.", "pregunta": "¿Por qué no?"}]})
        n = en.apply_contexto(ed, content, self._ctx(), {"executive_summary": es}, "2026-12-21")
        self.assertEqual(n, 1)
        out = apply_edits({"executive_summary": es}, ed.ajustes)["executive_summary"]
        self.assertIn("#### El contexto\n- [Según Reuters, Megaspeed habría desviado GPU a clientes sin verificar su identidad]"
                      "(/?date=2026-12-21&category=news#item-c1). *¿Quién verifica a quién renta el cómputo?*\n\n"
                      "#### Qué vigilar", out)

    def test_contexto_vacio(self):
        ed = en.Edition(notas=[_nota("a", "alta")])
        self.assertEqual(en.apply_contexto(ed, json.dumps({"notas": [], "contexto": []}), self._ctx(),
                                           {"executive_summary": "x"}, "2026-12-21"), 0)
        self.assertEqual(ed.ajustes, [])


class GoogleNews21DicTest(unittest.TestCase):
    def test_503_reintenta_segunda_pasada_y_cuenta(self):
        from datetime import datetime
        from agents.gatherers import regulator_sources as rs
        llamadas = []

        class Resp:
            def __init__(self, code):
                self.status_code, self.content = code, b"<rss><channel></channel></rss>"

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise Exception(f"{self.status_code} Service Unavailable")

        class Sesion:
            headers = {}

            def get(self, url, timeout=30):
                llamadas.append(url)
                return Resp(503 if len(llamadas) <= 9 else 200)

        specs = [rs.RegulatorSpec("MX", f"Q{i}", "", None, f"q{i}") for i in range(3)]
        stats = {}
        with mock.patch.dict(os.environ, {"GOOGLE_NEWS_REINTENTO_S": "0"}), mock.patch.object(rs.time, "sleep"):
            rs.collect(specs, datetime(2026, 12, 18), datetime(2026, 12, 21), session=Sesion(), stats=stats)
        # 3 consultas × 3 intentos = 9 fallidas; la segunda pasada responde 200.
        self.assertEqual(len(llamadas), 12)
        self.assertEqual((stats["consultas"], stats["fallidas"]), (3, 0))


class Arreglos21DicTest(unittest.TestCase):
    def test_resumen_semanal_fuera_del_grupo_y_texto_del_grupo(self):
        from agents.coverage_review import marcar_grupos
        corto = _a("a1", 90, title="1Password: entrevista falsa", url="https://securityweek.com/x")
        corto.item.content = "Una frase del RSS."
        largo = _a("b2", 80, title="1Password root cause", url="https://theregister.com/x")
        largo.item.content = "The Canadian security biz published its root cause analysis. " * 20
        semanal = _a("c3", 70, title="Week in review: 1Password, Deloitte", url="https://helpnetsecurity.com/x")
        marcar_grupos([corto, largo, semanal], [["a1", "b2", "c3"]])
        self.assertNotIn("medios_distintos", semanal.item.metadata)
        self.assertEqual(corto.item.metadata["medios_distintos"], 2)
        texto = en.source_text(corto.item, 1500)
        self.assertIn("[También lo cubre:", texto)
        self.assertIn("root cause analysis", texto)

    def test_contexto_sin_resumenes_ni_repetidos(self):
        a = _a("c1", 60, title="Week in review: soborno con la cartera europea")
        a.item.metadata = {"medios_distintos": 4}
        b = _a("c2", 60, title="Historia nueva")
        b.item.metadata = {"medios_distintos": 4, "posible_seguimiento": {"fecha": "2026-12-16"}}
        c = _a("c3", 60, title="Otra historia nueva")
        c.item.metadata = {"medios_distintos": 4}
        news = SimpleNamespace(all_items=[a, b, c], top_items=[])
        self.assertEqual([x.item.id for x in en.contexto_candidates({"news": news})], ["c3"])

    def test_notas_de_30_dias(self):
        import tempfile
        from pathlib import Path
        from agents.continuity.entities import posible_seguimiento, previous_notes_older
        with tempfile.TemporaryDirectory() as t:
            for f in ("2026-11-27", "2026-12-14", "2026-12-16", "2026-12-18"):
                d = Path(t) / "data" / f
                d.mkdir(parents=True)
                notas = [{"item_id": "ab12", "title": "1Password confirma una brecha", "url": "https://x/1"}] if f == "2026-11-27" else []
                (d / "summary.json").write_text(json.dumps({"edition": {"notas": notas}}))
            pool = previous_notes_older(t, "2026-12-21")
            self.assertEqual([p["fecha"] for p in pool], ["2026-11-27"])
            pista = posible_seguimiento("Una entrevista falsa llevó a la brecha de 1Password", "https://y", pool, {},
                                        titulo="Una entrevista falsa llevó a la brecha de 1Password")
            self.assertEqual(pista["fecha"], "2026-11-27")

#!/usr/bin/env python3
"""Revisión mecánica de la edición antes de publicar (sin IA, sin costo).

25 nov: 16 de las 34 correcciones de la edición fueron mecánicas (nombres de fuente
crudos, autor "Unknown", frases en inglés, comentarios internos, país mal
etiquetado). Ese tipo de error no debería llegar al revisor editorial. Este script
recorre lo que se va a publicar y lista cada caso; la corrida lo sube como artefacto
`lint` y la revisión técnica lo cuenta. No modifica nada ni bloquea la publicación:
el arreglo va en el código que lo produjo.

Uso:
    python3 scripts/lint_edicion.py --web-dir web --date 2026-11-27 [--out lint/lint.json]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from generators.source_names import AUTOR_GENERICO_RE, GENERIC, HOSTS  # noqa: E402
from generators.region import is_latam as _is_latam  # noqa: E402

NOMBRES_OK = {v.lower() for v in HOSTS.values()} | {"pymnts.com", "eldiario.es"}

CATEGORIAS = ("news", "research", "social")
INGLES = re.compile(r"\b(yesterday|as first reported|also flagged|following yesterday|building on yesterday|"
                    r"continuing our coverage|according to)\b", re.I)
INTERNOS = re.compile(r"(la etiqueta (de la fuente|del origen)|conviene verificar la jurisdicci|este ciclo|"
                      r"solo tiene \*{0,2}\w+\*{0,2} candidatos|se descartaron|indicada en el t[ií]tulo|queda detr[aá]s de|"
                      r"el texto disponible solo contiene|el contenido disponible solo contiene|(?:el|la) (?:aviso|texto|contenido|extracto) recibid[oa]|"
                      r"la fuente solo incluye el t[ií]tulo|aparece truncad[oa]|solo contiene el t[ií]tulo|empresa observada;|no guarda relaci[oó]n con el radar|"
                      r"\bnota sobre [A-ZÁÉÍÓÚ][^:]{2,60} \(empresa|por eso queda al final|m[aá]s divulgativa que informativa|solo hab[ií]a \d+ candidatas|t[ií]tulo truncado en la fuente|"
                      r"el contenido disponible (?:es|solo)|solo tienen? el titular|el lote (?:contiene|es muy)|solo llegaron \w+ candidat|"
                      r"la lista no (?:alcanza|llega)|solo por falta de alternativas|las etiquetas (?:mencionan|indican)|su valor para el radar)", re.I)
TITULO_SUFIJO = re.compile(r"(\s[-–|•]\s[A-ZÁÉÍÓÚ][\w .-]{1,30}$|\(\d{1,2}:\d{2}\s*h\)\s*$)")
ENLACE = re.compile(r"/\?date=([0-9-]{10})&(?:amp;)?category=(\w+)#item-([0-9a-fA-F]+)")
FUENTE_CRUDA = re.compile(r"(^page \d+\s*[-–|]|\s-\s*articles$|^www\.|^[a-z0-9-]+(\.[a-z0-9-]+)+$|\.(mx|com|org|net)$|[.:;,]$|\brss\b|\bfeed\b|^stories by .+ on medium$)", re.I)
LATAM_TLD = {"mx", "es", "co", "ar", "cl", "pe", "cr", "gt", "do", "ec", "ve", "uy", "py", "bo",
             "pa", "hn", "sv", "ni", "cu", "pr", "br"}
LATAM_MEDIOS = {"ciberseguridad latam", "el economista", "diario gestión", "la nación", "dpl news",
                "el financiero", "expansión", "milenio", "el tiempo", "portafolio", "eldiario.es",
                "el país", "r3d", "derechos digitales", "teletica", "diario financiero", "iupana"}
LATAM_PAISES = re.compile(r"\b(méxico|mexic|latinoam|españa|colombia|argentina|chile|perú|peru|costa rica|"
                          r"guatemala|ecuador|uruguay|paraguay|bolivia|venezuela|panamá|reniec|banxico|"
                          r"condusef|cnbv|inai|aepd|incibe)\w*", re.I)


def _texts(obj: Any, path: str = "") -> Iterable[Tuple[str, str]]:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.endswith("_html") or k in ("url", "id", "item_id", "link", "image", "hero"):
                continue
            yield from _texts(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _texts(v, f"{path}[{i}]")
    elif isinstance(obj, str):
        yield path, obj


_VACIAS = set("""para como sobre entre desde hasta donde cuando porque aunque tambien según segun
este esta estos estas otro otra otros otras puede pueden sobre tras ante bajo cada todo toda todos
todas mismo misma ademas además hacia that this with from have been their which about into after
dice dijo informa informó afirma reporta publicó publica nueva nuevo nuevos nuevas""".split())


def frase_ini(texto: str, pos: int) -> int:
    """Inicio de la oración que contiene pos."""
    previo = texto[:pos]
    return max(previo.rfind(". "), previo.rfind("\n"), previo.rfind("; ")) + 1


def _raices(texto: str) -> set:
    import unicodedata
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return {w[:5] for w in re.findall(r"[a-z0-9]{4,}", t) if w not in _VACIAS}


_ATRAS_EN = re.compile(r"\b(pushes|pushed|delays?|delayed|postpones?|postponed|moves? back|moving back|pushed back)\b", re.I)
_ADELANTE_EN = re.compile(r"\b(brings? forward|brought forward|accelerates?|accelerated|moves? up|ahead of schedule)\b", re.I)
_ADELANTE_ES = re.compile(r"\b(adelanta|adelantó|acelera|aceleró|anticipa|anticipó)\b", re.I)
_ATRAS_ES = re.compile(r"\b(aplaza|aplazó|retrasa|retrasó|pospone|pospuso|demora)\b", re.I)


_POOL: Dict[str, Any] = {}


def _seguimientos_a_revisar(summary: Dict[str, Any], notas: List[Dict[str, Any]]):
    for i, n in enumerate(notas):
        yield f"summary.json:edition.notas[{i}]", str(n.get("que_paso") or ""), n.get("item_id")
    for linea in str(summary.get("executive_summary") or "").splitlines():
        if linea.lstrip().startswith("- "):
            for m in ENLACE.finditer(linea):
                yield "summary.json:executive_summary", linea, m.group(3)


def _pista_seguimiento(day_dir: Path, item: Dict[str, Any]):
    try:
        from agents.continuity.entities import (posible_seguimiento, previous_entries, previous_notes,
                                                previous_notes_older)
    except Exception:  # noqa: BLE001 - el lint corre también sin el paquete
        return None
    clave = str(day_dir)
    if clave not in _POOL:
        web_dir, fecha = str(day_dir.parent.parent), day_dir.name
        notas = previous_notes(web_dir, fecha)
        ya = {str(n.get("item_id")) for n in notas}
        pool = notas + [e for e in previous_entries(web_dir, fecha) if str(e.get("item_id")) not in ya]
        ya = {str(n.get("item_id")) for n in pool}
        _POOL[clave] = pool + [e for e in previous_notes_older(web_dir, fecha) if str(e.get("item_id")) not in ya]
    titulo = str(item.get("title") or "")
    texto = f"{titulo} {str(item.get('content') or '')[:2500]}"
    pista = posible_seguimiento(texto, str(item.get("url") or ""), _POOL[clave], {}, titulo=titulo)
    if pista and str(pista.get("motivo", "")).startswith(("misma URL", "mismo CVE", "en los dos títulos")):
        return pista
    return None


def lint(day_dir: Path) -> List[Dict[str, str]]:
    found: List[Dict[str, str]] = []

    def add(tipo: str, donde: str, texto: str) -> None:
        found.append({"tipo": tipo, "donde": donde, "texto": texto[:200]})

    summary = json.loads((day_dir / "summary.json").read_text(encoding="utf-8"))
    docs = {"summary.json": summary}
    for cat in CATEGORIAS:
        f = day_dir / f"{cat}.json"
        if f.exists():
            docs[f"{cat}.json"] = json.loads(f.read_text(encoding="utf-8"))

    # 11 dic: el título traducido de Sri Lanka decía «adelanta» y la fuente «pushes …
    # to January / moving back». Aviso (no bloquea) cuando el título en español y el
    # original apuntan en direcciones opuestas.
    for cat in CATEGORIAS:
        for i, it in enumerate((docs.get(f"{cat}.json") or {}).get("items") or []):
            es = str(it.get("title") or "")
            en = f'{it.get("title_original") or ""} {str(it.get("content") or "")[:300]}'
            atras = _ATRAS_EN.search(en) and _ADELANTE_ES.search(es)
            adelante = _ADELANTE_EN.search(en) and _ATRAS_ES.search(es)
            if atras or adelante:
                add("titulo_invertido", f"{cat}.json:items[{i}].title",
                    f"{es} · original: {it.get('title_original') or ''}")

    for name, doc in docs.items():
        for path, value in _texts(doc):
            if path.endswith(("title_original", "content", "original_title", "reference_text")) \
                    or ".reparaciones" in path \
                    or ".freshness" in path \
                    or path.startswith("reparaciones"):
                continue  # el original en inglés y el registro de correcciones son legítimos
            if path.endswith(".source") or path == "source":
                low = value.strip().lower()
                if low not in NOMBRES_OK and (low in GENERIC or FUENTE_CRUDA.search(value.strip())):
                    add("fuente_cruda", f"{name}:{path}", value)
                continue
            if path.endswith(".author"):
                v = value.strip().lower()
                if v in ("unknown", "desconocido", "newsletter", "admin", "staff", "editor", "redacción") \
                        or AUTOR_GENERICO_RE.search(v) \
                        or (re.search(r"\S+@\S+\.\w+", v) and not v.startswith("@")):
                    add("autor_generico", f"{name}:{path}", value)
                continue
            if path.endswith(".title") and TITULO_SUFIJO.search(value):
                add("titulo_con_medio", f"{name}:{path}", value)
            if INGLES.search(value) and not path.endswith(("summary_en", "quote")):
                add("ingles", f"{name}:{path}", INGLES.search(value).group(0) + " … " + value[:120])
            m_int = INTERNOS.search(value)
            if m_int:
                add("comentario_interno", f"{name}:{path}", f"«{m_int.group(0)}» … {value[:120]}")

    notas = (summary.get("edition") or {}).get("notas") or []
    # 9 dic: avisos nuevos (no bloquean). Las notas se pintan como texto plano, y
    # «Lo principal» no coincidió con el titular en 5 ediciones seguidas.
    for i, n in enumerate(notas):
        for campo in ("title", "que_paso", "por_que_importa", "pregunta_de_fondo"):
            v = str(n.get(campo) or "")
            if re.search(r"\*[^*\s][^*]*\*", v):
                add("markdown_crudo", f"summary.json:edition.notas[{i}].{campo}", v)
    resumen = str(summary.get("executive_summary") or "")
    m_lp = re.search(r"#### Lo principal\s*\n(.*?)(?:\n####|\Z)", resumen, re.S)
    if notas and m_lp:
        primero = ENLACE.search(m_lp.group(1))
        if not primero or primero.group(3) != str(notas[0].get("item_id")):
            add("principal_no_titular", "summary.json:executive_summary",
                f"titular {notas[0].get('item_id')} · primer enlace {primero.group(3) if primero else 'ninguno'}")
    # 2 dic: nota cuya entrada ya tiene seguimiento confirmado y no lo dice.
    for i, n in enumerate(notas):
        cat = n.get("category") or "news"
        item = next((it for it in (docs.get(f"{cat}.json") or {}).get("items") or []
                     if str(it.get("id")) == str(n.get("item_id"))), None)
        if item and item.get("continuation") and not str(n.get("que_paso") or "").lower().startswith("seguimiento"):
            add("seguimiento_sin_marca", f"summary.json:edition.notas[{i}]",
                str((item.get("continuation") or {}).get("original_date") or ""))
    # 21 dic: una recolección degradada (Google News caído) tiene que verse aquí también.
    estado = summary.get("collection_status") if isinstance(summary.get("collection_status"), dict) else {}
    for d in estado.get("degradations") or []:
        add("recoleccion_degradada", "summary.json:collection_status", str(d)[:160])
    # 18 dic (paso 5e): el mismo cruce sin IA que la continuidad (misma URL, mismo CVE o
    # un nombre distintivo en los dos títulos, contra las notas y las entradas de las 3
    # ediciones anteriores), para las notas y las viñetas del resumen.
    for donde, texto, item_id in _seguimientos_a_revisar(summary, notas):
        if re.search(r"seguimiento|ya rese[nñ]ad|rese[nñ]ad[oa] el \d|rese[nñ][oó]", texto, re.I):
            continue
        item = next((it for cat in CATEGORIAS for it in (docs.get(f"{cat}.json") or {}).get("items") or []
                     if str(it.get("id")) == str(item_id)), None)
        pista = _pista_seguimiento(day_dir, item) if item else None
        if pista:
            add("seguimiento_sin_marca", donde, f"{pista['fecha']} · {pista['motivo']}"[:160])
    # 30 nov: un «Qué pasó» terminó a media palabra («…solo ll…»).
    for i, n in enumerate(notas):
        for campo in ("que_paso", "por_que_importa", "pregunta_de_fondo"):
            v = str(n.get(campo) or "").rstrip()
            if v.endswith("…") and not v[:-1].rstrip().endswith((".", "?", "!", "»", '"')):
                add("texto_cortado", f"summary.json:edition.notas[{i}].{campo}", v[-80:])
    resumen = summary.get("executive_summary") or ""
    # 27 nov: cada nota de la región debe estar en el resumen (antes bastaba una).
    for n in notas:
        if _is_latam(n) and f"#item-{n.get('item_id')}" not in resumen:
            add("latam_fuera_del_resumen", "summary.json:executive_summary", str(n.get("title") or "")[:120])
    # 27 nov: enlaces internos a entradas que no se publicaron.
    ids = {cat: {str(it.get("id")) for it in (docs.get(f"{cat}.json") or {}).get("items") or []}
           for cat in CATEGORIAS if f"{cat}.json" in docs}
    fecha = day_dir.name
    for path, value in _texts(summary):
        for m in ENLACE.finditer(value):
            if m.group(1) == fecha and m.group(2) in ids and m.group(3) not in ids[m.group(2)]:
                add("enlace_roto", f"summary.json:{path}", m.group(0))
    # 30 nov (revisión de Instinct, opción 2a): un enlace que lleva a otra nota (el 27,
    # el de 404 Media). Aviso, no bloquea: si el contexto del enlace no comparte ninguna
    # palabra con el título y el resumen de la entrada a la que apunta, se marca.
    entradas = {cat: {str(it.get("id")): it for it in (docs.get(f"{cat}.json") or {}).get("items") or []}
                for cat in CATEGORIAS if f"{cat}.json" in docs}
    medios = {str(it.get("source") or "").strip() for cat in entradas.values() for it in cat.values()}
    medios = {x for x in medios if len(x) >= 4 and x.lower() not in GENERIC}
    for path, value in _texts(summary):
        if path.endswith("_html"):
            continue
        for m in re.finditer(r"\[([^\]]+)\]\((/\?date=([0-9-]+)&category=(\w+)#item-([0-9a-fA-F]+))\)", value):
            if m.group(3) != fecha or m.group(4) not in entradas:
                continue
            target = entradas[m.group(4)].get(m.group(5))
            if not target:
                continue
            contexto = value[max(0, m.start() - 90):m.start()] + " " + m.group(1)
            propias = _raices(contexto)
            destino = _raices(" ".join(str(target.get(k) or "") for k in ("title", "title_original", "summary", "source", "author")))
            # 2 dic: «en más de 400 organizaciones» cuando la fuente dice «across 400».
            ini = max(frase_ini(value, m.start()), 0)
            prev_link = value.rfind(")", ini, m.start())
            ini = max(ini, prev_link + 1)  # desde el enlace anterior de la misma oración
            fin_m = re.search(r"(?<=[.;])\s|\n|\[", value[m.end():])
            oracion = value[ini:m.end() + (fin_m.start() if fin_m else len(value) - m.end())]
            oracion = re.sub(r"\b404 Media\b", " ", oracion)
            oracion = re.sub(r"\]\([^)]*\)", "]", oracion)  # sin las URL de los enlaces
            oracion = re.sub(r"\b\d{1,2} de (?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|"
                             r"septiembre|octubre|noviembre|diciembre)\b", " ", oracion)
            fuente_txt = " ".join(str(target.get(k) or "") for k in ("title", "title_original", "summary", "content"))
            cifras_fuente = {re.sub(r"\D", "", c) for c in re.findall(r"\d[\d.,]*", fuente_txt)}
            # 21 dic: «$319 billion» es «319.000 millones» (3 falsos positivos el 21 dic).
            for b in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(?:billion|bn|B)\b", fuente_txt):
                try:
                    cifras_fuente.add(str(round(float(b.group(1).replace(",", ".")) * 1000)))
                except ValueError:
                    pass
            for c in re.finditer(r"(más de |mas de |casi |cerca de )?(\d[\d.,]*\d|\d+)( ?%)?", oracion):
                dig = re.sub(r"\D", "", c.group(2))
                if (len(dig) < 3 and not c.group(3)) or re.fullmatch(r"(19|20)\d\d", dig):
                    continue
                if dig not in cifras_fuente:
                    add("cifra_dudosa", f"summary.json:{path}", f"{c.group(0)} no está en la entrada: «{m.group(1)}»")
                elif c.group(1) and c.group(1).startswith("m") and not re.search(
                        r"(over|more than|más de|mas de|above|exceed\w*)\W{1,3}" + r"[\d.,]*".join(dig), fuente_txt, re.I):
                    add("cifra_dudosa", f"summary.json:{path}", f"«{c.group(0)}»: la fuente no dice «más de»")
            if len(propias) >= 3 and not (propias & destino):
                add("enlace_dudoso", f"summary.json:{path}", f"«{m.group(1)}» → {str(target.get('title') or '')[:80]}")
                continue
            # Atribución: si la frase nombra a un medio de la edición y no es el de la
            # entrada enlazada (ni su vía ni "También lo cubren"), se marca. 27 nov:
            # «404 Media describe ARTEX» enlazaba a The Record.
            frase = value[:m.start()]
            # Desde el fin de la oración anterior o del enlace anterior, lo que esté más cerca.
            corte = max(frase.rfind(". "), frase.rfind("\n"), frase.rfind("; "), frase.rfind(")"))
            frase = frase[corte + 1:]
            propios = {str(target.get("source") or ""), str(target.get("author") or "")}
            propios |= {str(a.get("source") or "") for a in target.get("tambien_en") or [] if isinstance(a, dict)}
            via = target.get("via") if isinstance(target.get("via"), dict) else {}
            propios.add(str(via.get("source") or ""))
            # Letras y dígitos solamente: «404 Media» coincide con el autor «@404media.co».
            plano = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())  # noqa: E731
            propios_pl = {plano(x) for x in propios if x}
            nombrados = {x for x in medios if re.search(r"(?<!\w)" + re.escape(x) + r"(?!\w)", frase)}
            base = plano(str(target.get("source") or "").split(" (")[0])
            if base and base in plano(frase):
                continue  # la frase también nombra al medio correcto
            # 2 dic: «CISA alertó…» enlazado a CyberScoop no es error: CISA es el sujeto
            # que la entrada cita. Si la entrada menciona al nombrado, no se marca.
            cuerpo = plano(" ".join(str(target.get(k) or "") for k in ("title", "title_original", "summary", "content")))
            nombrados = {n for n in nombrados if plano(n) not in cuerpo}
            if nombrados and not any(any(plano(n) and plano(n) in p for p in propios_pl)
                                     for n in nombrados):
                add("atribucion_dudosa", f"summary.json:{path}",
                    f"{', '.join(sorted(nombrados))} → la entrada es de {target.get('source')}: «{m.group(1)}»")
    # 2 dic: «Según RSS de noticias de tecnologia:» en el resumen ejecutivo.
    for path, value in _texts(summary):
        if path.endswith("_html"):
            continue
        for m in re.finditer(r"[Ss]eg[uú]n ([^:,.\[\]\n]{3,60})[:,]", value):
            nombre = m.group(1).strip()
            if FUENTE_CRUDA.search(nombre) or nombre.lower() in GENERIC:
                add("fuente_cruda", f"summary.json:{path}", nombre)
    for m in re.finditer(r"^#+\s*([^\n]*latinoam[^\n]*)$", resumen, re.I | re.M):
        start = m.end()
        nxt = re.search(r"^#+\s", resumen[start:], re.M)
        seccion = resumen[start:start + (nxt.start() if nxt else len(resumen))]
        if not LATAM_PAISES.search(seccion):
            add("seccion_latam_vacia", "summary.json:executive_summary", m.group(1))
    return found


# 27 nov (decisión de Hiram): estos tipos ya los corrige el código antes de
# publicar; si aparece uno es un bug y la edición no se publica hasta repararla.
# fuente_cruda no bloquea: un dominio sin nombre conocido (p. ej. ncsc.gov.uk) se
# muestra como dominio, que es legible aunque no ideal.
BLOQUEANTES = ("enlace_roto", "autor_generico", "texto_cortado")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--web-dir", default="web")
    ap.add_argument("--date", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--github-output", default="", help="archivo $GITHUB_OUTPUT para escribir bloquea=true|false")
    args = ap.parse_args()
    day_dir = Path(args.web_dir) / "data" / args.date
    if not (day_dir / "summary.json").exists():
        print(f"No existe {day_dir}/summary.json", file=sys.stderr)
        return 1
    found = lint(day_dir)
    by_type: Dict[str, int] = {}
    for f in found:
        by_type[f["tipo"]] = by_type.get(f["tipo"], 0) + 1
    bloqueantes = {t: n for t, n in by_type.items() if t in BLOQUEANTES}
    report = {"date": args.date, "total": len(found), "por_tipo": by_type,
              "bloqueantes": bloqueantes, "hallazgos": found}
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Revisión mecánica {args.date}: {len(found)} hallazgos {by_type}")
    if bloqueantes:
        print(f"BLOQUEA la publicación: {bloqueantes}")
    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as fh:
            fh.write(f"bloquea={'true' if bloqueantes else 'false'}\n")
    for f in found[:60]:
        print(f"  [{f['tipo']}] {f['donde']}: {f['texto']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

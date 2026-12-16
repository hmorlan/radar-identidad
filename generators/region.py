"""Notas de México, Latinoamérica y España: la audiencia del radar.

23, 25 y 27 nov: el resumen ejecutivo dejó fuera una nota de la región en las tres
ediciones (la revisión mecánica solo pedía una). Aquí vive la regla para reconocerlas
(la usan scripts/lint_edicion.py y el orquestador, que agrega al resumen la que falte).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List
from urllib.parse import urlparse

LATAM_TLD = {"mx", "es", "co", "ar", "cl", "pe", "cr", "gt", "do", "ec", "ve", "uy", "py", "bo",
             "pa", "hn", "sv", "ni", "cu", "pr", "br"}
LATAM_MEDIOS = {"ciberseguridad latam", "el economista", "diario gestión", "la nación", "dpl news",
                "el financiero", "expansión", "milenio", "el tiempo", "portafolio", "eldiario.es",
                "el país", "r3d", "derechos digitales", "teletica", "diario financiero", "iupana",
                "bloomberg línea"}
LATAM_PAISES = re.compile(r"\b(méxico|mexic|latinoam|españa|colombia|argentina|chile|perú|peru|costa rica|"
                          r"guatemala|ecuador|uruguay|paraguay|bolivia|venezuela|panamá|brasil|brazil|reniec|banxico|"
                          r"condusef|cnbv|inai|aepd|incibe|indecopi)\w*", re.I)


def is_latam(nota: Dict[str, Any]) -> bool:
    host = (urlparse(str(nota.get("url") or "")).hostname or "").lower()
    tld = host.rsplit(".", 1)[-1] if "." in host else ""
    text = " ".join(str(nota.get(k) or "") for k in ("title", "que_paso"))
    return (tld in LATAM_TLD or str(nota.get("source") or "").lower() in LATAM_MEDIOS
            or bool(LATAM_PAISES.search(text)))


# 13 dic (lugar fijo): Latinoamérica sin España. La regla de arriba incluye a España
# porque es audiencia del radar; el hueco que se repetía (11 dic) era la región.
_ES_MARCAS = re.compile(r"\b(españa|aepd|incibe|cnmv)\b", re.I)
_ES_MEDIOS = {"el país", "eldiario.es"}


def is_latinoamerica(nota: Dict[str, Any]) -> bool:
    """Como ``is_latam`` pero sin España (dominio .es, medios y marcas españolas)."""
    host = (urlparse(str(nota.get("url") or "")).hostname or "").lower()
    tld = host.rsplit(".", 1)[-1] if "." in host else ""
    source = str(nota.get("source") or "").lower()
    if tld == "es" or source in _ES_MEDIOS:
        return False
    text = " ".join(str(nota.get(k) or "") for k in ("title", "que_paso"))
    sin_espana = _ES_MARCAS.sub(" ", text)
    return (tld in LATAM_TLD or source in LATAM_MEDIOS
            or bool(LATAM_PAISES.search(sin_espana)))


_SECCION = re.compile(r"^#{2,4}\s*[^\n]*latinoam[^\n]*$", re.I | re.M)


def _bullet(n: Dict[str, Any], date: str) -> str:
    from generators.source_names import display_source
    medio = display_source(str(n.get("source") or ""), str(n.get("url") or "")) or "la fuente"
    return (f"- Según {medio}: [{str(n.get('title') or '').strip()}]"
            f"(/?date={date}&category={n.get('category') or 'news'}#item-{n.get('item_id')}).")


def _insert(summary: str, section: re.Pattern, header: str, bullets: str) -> str:
    m = section.search(summary or "")
    if m:
        nxt = re.search(r"^#{2,4}\s", summary[m.end():], re.M)
        pos = m.end() + (nxt.start() if nxt else len(summary) - m.end())
        before = summary[:pos].rstrip("\n")
        rest = summary[pos:].lstrip("\n")
        return before + "\n" + bullets + "\n\n" + rest if rest.strip() else before + "\n" + bullets + "\n"
    # Sin la sección: antes de «Qué vigilar» si existe, si no al final.
    q = re.search(r"^#{2,4}\s*Qu[eé] vigilar", summary or "", re.I | re.M)
    if q:
        return summary[:q.start()].rstrip("\n") + f"\n\n#### {header}\n" + bullets + "\n\n" + summary[q.start():]
    return (summary or "").rstrip("\n") + f"\n\n#### {header}\n" + bullets + "\n"


_LO_QUE_CAMBIA = re.compile(r"^#{2,4}\s*Lo que cambia[^\n]*$", re.I | re.M)


def ensure_latam_in_summary(summary: str, notas: List[Dict[str, Any]], date: str) -> str:
    """Agrega al resumen una viñeta por cada nota de la edición que no enlace: las de la
    región en su sección y (2 dic, la FCA faltó) las demás en «Lo que cambia». La
    viñeta usa solo el título y la fuente de la nota (ya verificada): no agrega hechos."""
    faltan = [n for n in notas if f"#item-{n.get('item_id')}" not in (summary or "")]
    region = [n for n in faltan if is_latam(n)]
    otras = [n for n in faltan if not is_latam(n)]
    if region:
        summary = _insert(summary, _SECCION, "Regulación, Latinoamérica y España",
                          "\n".join(_bullet(n, date) for n in region))
    if otras:
        summary = _insert(summary, _LO_QUE_CAMBIA, "Lo que cambia",
                          "\n".join(_bullet(n, date) for n in otras))
    return summary

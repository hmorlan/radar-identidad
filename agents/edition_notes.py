"""Notas de la edición y su verificación (Radar de Identidad).

Fase 4.2 — Redacción: el modelo principal recibe los mejores candidatos de todas
las categorías y escribe entre 4 y 8 notas con el formato del radar:
Qué pasó · Por qué importa · La pregunta de fondo (opcional) · Nivel de señal.

Fase 4.3 — Verificación: una segunda pasada contrasta cada nota con el texto de
su fuente. Cada nota sale ``verificada``, ``corregida`` (con el texto corregido)
o se descarta. Si la verificación falla por completo, las notas se publican
marcadas ``sin_verificar`` y la corrida queda degradada.

Fase 4.4 — Coherencia: si la verificación corrigió o descartó alguna nota, una
pasada corta revisa el titular, el resumen ejecutivo, los resúmenes por categoría
y los temas (que se escribieron antes, a partir de los análisis sin verificar) y
devuelve reemplazos mínimos para las frases que contradicen la corrección. Así una
corrección no se queda solo en la nota (corrida del 17 nov: la nota decía que los
deepfakes fueron rechazados y el resumen, que superaban la verificación).

Las instrucciones viven en ``config/prompts.yaml`` (``orchestration.edition_notes``,
``orchestration.edition_fact_check`` y ``orchestration.edition_coherence``); aquí
solo se arma el contexto, se valida la respuesta y se aplica el resultado.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .base import AnalyzedItem, CategoryReport, extract_json_str
from .llm_client import ThinkingLevel, attempt_timeout
from generators.source_names import clean_author, clean_source, display_source
from .prompt_security import build_fenced_user_message, build_hardened_system, new_fence_nonce

logger = logging.getLogger(__name__)

SIGNALS = ("baja", "media", "alta")
VERDICTS = ("verificada", "corregida", "descartar")

# Candidates per category that reach the editor. Regulators arrive inside "news".
DEFAULT_LIMITS = {"news": 14, "research": 6, "social": 4, "reddit": 0}
CONTENT_CLIP = 1800


@dataclass
class EditionNote:
    item_id: str
    category: str
    title: str
    url: str
    source: str
    published: str
    que_paso: str
    por_que_importa: str
    senal: str
    pregunta_de_fondo: Optional[str] = None
    verificacion: str = "sin_verificar"
    nota_verificacion: str = ""
    # Cuando la nota viene de un post que difunde otro texto: el post (vía de
    # descubrimiento) mientras url/source apuntan al original. {"source", "url"}.
    via: Optional[Dict[str, str]] = None
    # "publicacion" (la fecha es la de la fuente) o "anuncio" (arXiv sin fecha de
    # envío: es la del anuncio, y el sitio lo dice así).
    fecha_tipo: str = "publicacion"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Edition:
    titular: str = ""
    notas: List[EditionNote] = field(default_factory=list)
    degradations: List[str] = field(default_factory=list)
    # Notas que la verificación descartó: {"id", "titulo", "motivo"}.
    descartadas: List[Dict[str, str]] = field(default_factory=list)
    # Reemplazos de coherencia ya validados: {"campo", "antes", "despues", "motivo"}.
    # Viajan en el checkpoint para reaplicarse al reanudar.
    ajustes: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"titular": self.titular, "notas": [n.to_dict() for n in self.notas],
                "descartadas": self.descartadas, "ajustes": self.ajustes}

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "Edition":
        data = data or {}
        notes = []
        for raw in data.get("notas") or []:
            try:
                notes.append(EditionNote(**{k: raw.get(k) for k in EditionNote.__dataclass_fields__ if k in raw}))
            except TypeError:
                continue
        ajustes = [a for a in data.get("ajustes") or []
                   if isinstance(a, dict) and all(isinstance(a.get(k), str) for k in ("campo", "antes", "despues"))]
        descartadas = [d for d in data.get("descartadas") or [] if isinstance(d, dict)]
        return cls(titular=data.get("titular", ""), notas=notes,
                   descartadas=descartadas, ajustes=ajustes)


# Candidatos extra de noticias fuera del top 10: Latinoamérica y España, y lo que
# llega de reguladores y empresas o iniciativas observadas. Sin esto, en la corrida
# del 13 nov la Ley de Economía Digital (México) y Agent Name Service no llegaron al
# editor aunque sí se recolectaron.
EXTRA_REGIONAL = 4
EXTRA_MIN_SCORE = 45
_REGIONAL_COUNTRIES = {"MX", "ES", "CO", "AR", "CL", "PE", "CR", "GT", "LATAM"}
_ES_WORDS = re.compile(r"\b(?:el|la|los|las|del|para|por|con|una|que|en)\b", re.I)


def _is_regional_or_watched(a: AnalyzedItem) -> bool:
    item = a.item
    meta = item.metadata or {}
    if item.source_type in ("regulator", "empresa"):
        return True
    if str(meta.get("country", "")).upper() in _REGIONAL_COUNTRIES:
        return True
    return len(_ES_WORDS.findall(item.title or "")) >= 2  # título original en español


# Lugar fijo para Latinoamérica (decisión del 13 dic). El 11 dic ninguna de las 8
# notas era de la región aunque las reglas de Open Banking de la CNBV tenían 74
# puntos; la regla del prompt se daba por cumplida con una nota de España. Ahora el
# código pide al redactor, en la misma llamada, la nota de la mejor entrada de
# Latinoamérica con 70 puntos o más ("nota_reserva") y, si ninguna nota de la
# edición es de la región, la cambia por la nota que no es de señal alta con menor
# puntaje (nunca la principal). ``LATAM_FIJO=0`` lo apaga.
LATAM_MIN_SCORE = 70
_LATAM_COUNTRIES = {"MX", "CO", "AR", "CL", "PE", "CR", "GT", "LATAM", "BR", "UY", "EC", "DO",
                    "PA", "PY", "BO", "VE", "HN", "SV", "NI"}


def latam_fijo() -> bool:
    return os.getenv("LATAM_FIJO", "1") != "0"


def _es_latinoamerica(a: AnalyzedItem) -> bool:
    """Entrada de Latinoamérica (sin España). Si el recolector trae país, decide él."""
    from generators.region import is_latinoamerica
    item = a.item
    meta = item.metadata if isinstance(item.metadata, dict) else {}
    country = str(meta.get("country") or "").upper()
    if country:
        return country in _LATAM_COUNTRIES
    return is_latinoamerica({"url": item.url, "title": f"{item.title or ''} {getattr(a, 'titulo', '') or ''}",
                             "source": display_source(item.source or "", item.url or "")})


LATAM_OPCIONES = 3


def latam_reserves(candidates: Iterable[Tuple[str, AnalyzedItem]],
                   min_score: float = LATAM_MIN_SCORE, n: int = LATAM_OPCIONES) -> List[AnalyzedItem]:
    """Las mejores entradas de Latinoamérica (hasta ``n``) que llegan a ``min_score``.
    El redactor elige entre ellas: en el replay del 11 dic el puntaje más alto era una
    alerta de consumo (stickers de WhatsApp, 84) y la de más peso, las reglas de Open
    Banking de la CNBV (74)."""
    # 16 dic: nunca una entrada de solo titular (La Paz llegó sin texto y salió ambigua).
    region = [a for cat, a in candidates
              if cat != "research" and (a.importance_score or 0) >= min_score and _es_latinoamerica(a)
              and _con_texto(a)]
    return sorted(region, key=lambda a: -(a.importance_score or 0))[:n]


def _con_texto(a: AnalyzedItem) -> bool:
    """Más texto que el título (mismo criterio que la zona gris)."""
    return len(" ".join((a.item.content or "").split())) > len(a.item.title or "") + 80


def latam_reserve(candidates: Iterable[Tuple[str, AnalyzedItem]],
                  min_score: float = LATAM_MIN_SCORE) -> Optional[AnalyzedItem]:
    """La mejor entrada de Latinoamérica entre los candidatos, si llega a ``min_score``."""
    opciones = latam_reserves(candidates, min_score, 1)
    return opciones[0] if opciones else None


# «El contexto» (paso 5c, decisión 10 del 7 dic; entra el lunes 21): hasta 3 historias que
# cubren muchos medios, que no son nota y que tienen un ángulo indirecto pero plausible de
# confianza. Las candidatas las elige el código por medios distintos (paso 5); el redactor
# escoge en la misma llamada de notas y el editor final las revisa con el texto completo.
CONTEXTO_MIN_MEDIOS = int(os.getenv("CONTEXTO_MIN_MEDIOS", "3"))
CONTEXTO_CANDIDATAS = 6
CONTEXTO_MAX = 3


from .coverage_review import es_resumen  # noqa: E402


def contexto_on() -> bool:
    return os.getenv("CONTEXTO", "1") != "0"


def contexto_candidates(category_reports: Dict[str, CategoryReport]) -> List[AnalyzedItem]:
    news = category_reports.get("news")
    out = []
    for a in (news.all_items if news else []) or []:
        meta = a.item.metadata if isinstance(a.item.metadata, dict) else {}
        fresh = meta.get("freshness") if isinstance(meta.get("freshness"), dict) else {}
        if meta.get("copia_de") or fresh.get("exclude_from_summaries") or fresh.get("exclude_from_top"):
            continue
        # 21 dic: ni resúmenes semanales ni lo que ya salió (el soborno con la cartera
        # europea llegó por el «Week in review» y ya se había reseñado el 9 y el 16).
        if es_resumen(a) or a.continuation or meta.get("posible_seguimiento"):
            continue
        if int(meta.get("medios_distintos") or 0) >= CONTEXTO_MIN_MEDIOS:
            out.append(a)
    out.sort(key=lambda a: (-int(a.item.metadata.get("medios_distintos") or 0), -(a.importance_score or 0)))
    return out[:CONTEXTO_CANDIDATAS]


def _contexto_context(candidates: List[Tuple[str, AnalyzedItem]], ctx: List[AnalyzedItem]) -> str:
    """El contexto de las notas con las candidatas de «El contexto» marcadas."""
    ids_cand = {a.item.id for _, a in candidates}
    solo = [("news", a) for a in ctx if a.item.id not in ids_cand]
    records = json.loads(candidates_context(list(candidates) + solo))
    marcados = {a.item.id: a for a in ctx}
    for r in records:
        if r["id"] in marcados:
            r["candidato_contexto"] = True
            r["medios_distintos"] = int(marcados[r["id"]].item.metadata.get("medios_distintos") or 0)
            if r["id"] not in ids_cand:
                r["solo_contexto"] = True
    return json.dumps(records, ensure_ascii=False, indent=1)


def apply_contexto(edition: "Edition", content: str, ctx: List[AnalyzedItem], derived: Dict[str, str],
                   target_date: str) -> int:
    """Valida «contexto» y agrega la sección al resumen ejecutivo como un ajuste, antes
    del editor final para que la revise contra el texto completo. Devuelve cuántas."""
    try:
        raws = _parse(content, ("notas",)).get("contexto") or []
    except Exception:  # noqa: BLE001
        return 0
    validos = {a.item.id: a for a in ctx}
    notas = {n.item_id for n in edition.notas}
    lineas, usados = [], set()
    texto = apply_edits(dict(derived or {}), edition.ajustes).get("executive_summary", "")
    for raw in raws if isinstance(raws, list) else []:
        if not isinstance(raw, dict):
            continue
        iid = str(raw.get("id") or "")
        que = " ".join(str(raw.get("que_paso") or "").split())
        pregunta = " ".join(str(raw.get("pregunta") or "").split())
        if iid not in validos or iid in notas or iid in usados:
            continue
        if not (40 <= len(que) <= 260 and que[-1:] in ".!?") or not (15 <= len(pregunta) <= 200 and pregunta.endswith("?")):
            logger.warning("El contexto: entrada descartada por formato: %s", iid)
            continue
        # 23 dic: skills.sh estaba en «Lo que cambia» y se repitió en «El contexto».
        if f"#item-{iid}" in texto:
            logger.info("El contexto: %s ya está en el resumen; se omite", iid)
            continue
        usados.add(iid)
        enlace = f"/?date={target_date}&category=news#item-{iid}"
        lineas.append(f"- [{que[:-1]}]({enlace}){que[-1]} *{pregunta}*")
        if len(lineas) >= CONTEXTO_MAX:
            break
    if not lineas:
        logger.info("El contexto: sin historias (%d candidatas)", len(ctx))
        return 0
    seccion = "#### El contexto\n" + "\n".join(lineas)
    vigilar = re.search(r"^#{2,4}\s*Qu[eé] vigilar[^\n]*$", texto, re.M)
    if vigilar and texto.count(vigilar.group(0)) == 1:
        antes, despues = vigilar.group(0), seccion + "\n\n" + vigilar.group(0)
    else:
        cola = texto.rstrip()[-120:]
        if not cola or texto.count(cola) != 1:
            logger.warning("El contexto: no hay dónde insertar la sección")
            return 0
        antes, despues = cola, cola + "\n\n" + seccion
    edition.ajustes = list(edition.ajustes or []) + [{
        "campo": "executive_summary", "antes": antes, "despues": despues, "motivo": "«El contexto» (código)"}]
    logger.info("El contexto: %d historia(s): %s", len(lineas), ", ".join(sorted(usados)))
    return len(lineas)


def completar_grupos(category_reports: Dict[str, CategoryReport], items: Iterable[AnalyzedItem]) -> int:
    """Si una entrada no trae `grupo_textos` (corridas anteriores al 23 dic o grupos que
    plegó otra fase), se arma con las entradas marcadas `copia_de` hacia ella."""
    # 21 dic: la nota de 1Password se escribió sobre una copia (SecurityWeek, copia_de
    # The Hacker News): el grupo se arma por su clave, no solo desde la entrada principal.
    def clave(a: AnalyzedItem) -> str:
        meta = a.item.metadata if isinstance(a.item.metadata, dict) else {}
        return str(meta.get("copia_de") or a.item.id)

    grupos: Dict[str, List[AnalyzedItem]] = {}
    for rep in category_reports.values():
        for a in (rep.all_items or []) if rep else []:
            if not es_resumen(a):
                grupos.setdefault(clave(a), []).append(a)
    n = 0
    for a in items:
        meta = a.item.metadata if isinstance(a.item.metadata, dict) else {}
        otros = [c for c in grupos.get(clave(a), []) if c.item.id != a.item.id]
        if meta.get("grupo_textos") or not otros:
            continue
        a.item.metadata = meta
        meta["grupo_textos"] = [
            {"fuente": c.item.source or "", "titulo": c.item.title or "",
             "texto": " ".join(((c.item.metadata or {}).get("texto_completo") or c.item.content or "").split())[:3000]}
            for c in otros]
        n += 1
    return n


def collect_candidates(
    category_reports: Dict[str, CategoryReport],
    limits: Optional[Dict[str, int]] = None,
    extra_regional: int = EXTRA_REGIONAL,
) -> List[Tuple[str, AnalyzedItem]]:
    """Top items from every category, best first, without duplicates; plus a few
    regional or watched news items with a decent score from outside the top."""
    limits = {**DEFAULT_LIMITS, **(limits or {})}
    seen, out = set(), []
    for category, report in category_reports.items():
        for analyzed in (report.top_items or [])[: limits.get(category, 4)]:
            if analyzed.item.id in seen:
                continue
            seen.add(analyzed.item.id)
            out.append((category, analyzed))
    news = category_reports.get("news")
    if news and extra_regional > 0:
        extras = sorted(
            (a for a in (news.all_items or [])
             if a.item.id not in seen and (a.importance_score or 0) >= EXTRA_MIN_SCORE
             and _is_regional_or_watched(a)),
            key=lambda a: -(a.importance_score or 0),
        )[:extra_regional]
        for a in extras:
            seen.add(a.item.id)
            out.append(("news", a))
    # El lugar fijo necesita que la mejor entrada de Latinoamérica llegue al
    # redactor aunque los extras regionales se los lleven otras regiones.
    if news and latam_fijo() and latam_reserve(out) is None:
        mejor = latam_reserve([("news", a) for a in (news.all_items or []) if a.item.id not in seen])
        if mejor is not None:
            seen.add(mejor.item.id)
            out.append(("news", mejor))
    return out


# --------------------------------------------------------------------------
# Texto completo de la fuente para el redactor y el verificador
# --------------------------------------------------------------------------
# Muchos RSS solo traen un adelanto (mediana de 305 caracteres en la corrida del
# 17 nov; Payments Dive dio 143 para la billetera de ChatGPT y la nota tuvo que
# decir "el texto disponible no detalla…" cuando el artículo sí lo detallaba).
# Antes de redactar se baja la página de las noticias con texto corto. Sin costo
# de API; si la página falla o tiene muro de pago, se queda el texto del RSS.
FULLTEXT_MIN = 1200           # por debajo de esto se intenta bajar la página
FULLTEXT_CLIP = 2000          # lo que recibe el redactor de un texto completo
# 2026-11-20: con 4500 el prompt del redactor pasó de 37 mil a 65 mil caracteres y
# Opus (esfuerzo max) no terminó en 600 s en ninguno de los tres intentos. Además,
# el redactor y el verificador tienen su propio tope por intento (EDITION_LLM_TIMEOUT_SECONDS).
EDITION_TIMEOUT_DEFAULT = 1200.0
FULLTEXT_TIMEOUT = 15.0
FULLTEXT_CONCURRENCY = 6
# Páginas que responden 200 pero dicen "no encontrada" (INCIBE lo hizo el 17 nov).
_SOFT_404 = re.compile(r"p[aá]gina no encontrada|page not found|404 not found|no se ha encontrado la p[aá]gina", re.I)
_FULLTEXT_SKIP_HOSTS = ("news.google.com", "arxiv.org", "bsky.app", "mastodon")


def _edition_timeout() -> float:
    """Tope por intento del redactor y el verificador (EDITION_LLM_TIMEOUT_SECONDS)."""
    try:
        return max(60.0, float(os.getenv("EDITION_LLM_TIMEOUT_SECONDS") or EDITION_TIMEOUT_DEFAULT))
    except ValueError:
        return EDITION_TIMEOUT_DEFAULT


def _fetch_page(url: str) -> Tuple[str, str]:
    """Texto principal y fecha de publicación (AAAA-MM-DD o "") de una página.

    Bloqueante; se llama en un hilo.
    """
    import requests
    from bs4 import BeautifulSoup
    from .gatherers.link_follower import LinkFollower

    resp = requests.get(url, timeout=FULLTEXT_TIMEOUT, allow_redirects=True, headers={
        "User-Agent": "Mozilla/5.0 (compatible; RadarDeIdentidad/1.0; +https://radar.hirammorlan.com)"})
    resp.raise_for_status()
    if "html" not in resp.headers.get("content-type", "html"):
        return "", ""
    soup = BeautifulSoup(resp.content, "html.parser")
    fecha = published_date(soup)
    return LinkFollower()._extract_content(soup), fecha


_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
_JSONLD_DATE = re.compile(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})')


def published_date(soup: Any) -> str:
    """Fecha de publicación de un artículo (metadatos estándar), o "" si no la declara."""
    for attrs in ({"property": "article:published_time"}, {"property": "og:published_time"},
                  {"name": "article:published_time"}, {"itemprop": "datePublished"},
                  {"name": "date"}, {"name": "pubdate"}):
        tag = soup.find("meta", attrs=attrs)
        m = _DATE_RE.match((tag.get("content") or "").strip()) if tag else None
        if m:
            return m.group(1)
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        m = _JSONLD_DATE.search(script.string or script.get_text() or "")
        if m:
            return m.group(1)
    tag = soup.find("time", attrs={"datetime": True})
    m = _DATE_RE.match(tag["datetime"].strip()) if tag else None
    return m.group(1) if m else ""


def _fetch_url(category: str, a: AnalyzedItem) -> str:
    """Qué página bajar: el artículo que difunde un post, o la nota misma."""
    meta = a.item.metadata if isinstance(a.item.metadata, dict) else {}
    original = meta.get("enlace_original") or ""
    if category == "social" and original.startswith(("http://", "https://")):
        return original
    return a.item.url or ""


def _wants_full_text(category: str, a: AnalyzedItem, force: bool = False) -> bool:
    it = a.item
    url = _fetch_url(category, a).lower()
    if not url.startswith(("http://", "https://")) or any(h in url for h in _FULLTEXT_SKIP_HOSTS):
        return False
    meta = it.metadata if isinstance(it.metadata, dict) else {}
    if force:
        # 4 dic (editor final): toda entrada enlazada, aunque el RSS sea largo,
        # salvo las que ya tienen su texto completo.
        return not meta.get("texto_completo")
    if url != (it.url or "").lower():
        return True   # el original de un post: se baja siempre (texto y fecha)
    return category in ("news", "social") and len(it.content or "") < FULLTEXT_MIN


async def enrich_full_text(candidates: List[Tuple[str, AnalyzedItem]], force: bool = False) -> int:
    """Guarda en ``metadata['texto_completo']`` el texto de la página cuando el RSS es corto
    (o siempre, con ``force``)."""
    if os.getenv("EDITION_FULLTEXT", "1") == "0":
        return 0
    todo = [(cat, a) for cat, a in candidates if _wants_full_text(cat, a, force)]
    sem = asyncio.Semaphore(FULLTEXT_CONCURRENCY)

    async def one(cat: str, a: AnalyzedItem) -> bool:
        url = _fetch_url(cat, a)
        async with sem:
            try:
                text, fecha = await asyncio.wait_for(asyncio.to_thread(_fetch_page, url),
                                                     FULLTEXT_TIMEOUT + 5)
            except Exception as e:  # noqa: BLE001
                logger.info("Texto completo no disponible (%s): %s", type(e).__name__, url)
                return False
        if not isinstance(a.item.metadata, dict):
            a.item.metadata = {}
        if fecha and url != a.item.url:
            # Fecha del artículo que difunde el post (20 nov: WIRED era del 17,
            # el post de Bluesky del 19).
            a.item.metadata["fecha_original"] = fecha
        elif fecha and str(fecha)[:10] < str(a.item.published or "")[:10]:
            # 2 dic: la FCA llegó por Google News con fecha del 30 nov; la página declara
            # el 26. La fecha de publicación es la que declara la página.
            logger.info("Fecha declarada %s anterior a la de la entrada %s: %s",
                        fecha, a.item.published, url)
            a.item.metadata["fecha_declarada"] = fecha
            a.item.published = str(fecha)[:10] + "T00:00:00"
        text = " ".join((text or "").split())
        if _SOFT_404.search(text[:300]):
            logger.info("Texto completo descartado (página no encontrada): %s", url)
            return False
        if len(text) <= len(a.item.content or "") + 200:
            return False
        a.item.metadata["texto_completo"] = text
        return True

    got = sum(await asyncio.gather(*(one(c, a) for c, a in todo))) if todo else 0
    logger.info("Texto completo: %d de %d %s", got, len(todo),
                "entradas enlazadas" if force else "candidatos con RSS corto")
    return got


def source_text(it: Any, limit: int) -> str:
    """Texto de la fuente: el completo si se bajó, si no el del RSS; si es corto, más el
    de los otros medios del mismo hecho (21 dic)."""
    meta = it.metadata if isinstance(getattr(it, "metadata", None), dict) else {}
    full = meta.get("texto_completo")
    if full:
        return _clip(full, max(limit, FULLTEXT_CLIP))
    return _con_grupo(it, _clip(it.content, limit), limit)


GRUPO_MIN = 600


def _con_grupo(it: Any, texto: str, limit: int) -> str:
    """Si la entrada trae poco texto, agrega el de los otros medios que cuentan lo mismo,
    con su nombre para que se atribuya bien («[También lo cubre: The Register]»)."""
    meta = it.metadata if isinstance(getattr(it, "metadata", None), dict) else {}
    grupo = meta.get("grupo_textos") or []
    if len(texto) >= GRUPO_MIN or not grupo:
        return texto
    partes = [texto]
    resto = max(limit, 3000) - len(texto)
    for g in sorted(grupo, key=lambda g: -len(g.get("texto") or "")):
        if resto <= 200:
            break
        bloque = f"[También lo cubre: {g.get('fuente')}] {g.get('titulo')}. {g.get('texto')}"
        partes.append(_clip(bloque, resto))
        resto -= len(partes[-1])
    return "\n\n".join(partes)


def _clip(text: Optional[str], limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


# 25 dic: el verificador añade al final lo que faltaba (la segunda CVE de MongoDB, los
# 12 GB de ARTEX) y el tope de 900 lo borraba, con la nota marcada como corregida.
QUE_PASO_VERIFICADO = 1300


def _clip_sentence(text: Optional[str], limit: int) -> str:
    """Como _clip, pero para texto publicado: corta en la última oración completa.

    30 nov: el «Qué pasó» de SudoBench terminó en «…solo ll…» y se perdieron las
    cifras en que se apoyaba «Por qué importa»."""
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    head = text[:limit]
    from .staleness_checker import split_sentences
    partes = split_sentences(head)
    cut = len(head) - len(partes[-1]) - 2 if len(partes) > 1 else -1
    # 7 dic: una frase de 500 caracteres al final hacía caer al recorte duro
    # («…entornos de …») y la revisión mecánica bloqueó la edición. Si la última
    # oración no cabe, se corta en su último «;» o «,» y se cierra con punto.
    clausula = max(head.rfind("; "), head.rfind(", "))
    if clausula > cut and clausula >= limit * 3 // 4:
        logger.warning(f"Texto de nota recortado en una cláusula ({len(text)} > {limit} caracteres)")
        return head[:clausula].rstrip(" ,;") + "."
    if cut >= limit // 3:
        logger.warning(f"Texto de nota recortado a la última oración ({len(text)} > {limit} caracteres)")
        return head[:cut + 1].rstrip()
    if clausula >= limit // 2:
        return head[:clausula].rstrip(" ,;") + "."
    return _clip(text, limit)


def _seguimiento(a: AnalyzedItem) -> Optional[Dict[str, Any]]:
    """Seguimiento confirmado por la continuidad, o la pista sin IA de agents/continuity/entities."""
    c = getattr(a, "continuation", None)
    if c is not None and getattr(c, "original_date", ""):
        return {"fecha_original": c.original_date, "titulo_original": c.original_title,
                "tipo": c.continuation_type, "confirmado": True}
    pista = (getattr(a.item, "metadata", None) or {}).get("posible_seguimiento")
    if pista:
        return {"fecha_original": pista.get("fecha"), "titulo_original": pista.get("titulo"),
                "tipo": "posible", "confirmado": False, "motivo": pista.get("motivo")}
    return None


# 2 dic: CLEAR, Docker, Buda y la DIA salieron sin su respuesta, su parche o su
# alcance aunque el texto los traía. Estas frases se extraen sin IA y la verificación
# debe incluirlas o decir por qué no.
_OBLIGATORIO = re.compile(
    r"fixed\b[^.]{0,40}\b(?:version|v\d)|patched|has been fixed|corrigi[oó]|parche|CVE-\d{4}-\d+|"
    r"no (?:attacks|evidence|exploitation)|has not been (?:attributed|exploited)|"
    r"(?:is|are) investigating|investiga|said (?:in a statement|that)|told |spokesperson|portavoz|"
    r"declined to comment|did not respond|preliminary|believed to|allegedly|presuntamente|"
    r"we have not found|no hemos encontrado|denied|neg[oó]|remains operational|sigue operando",
    re.I)


def datos_obligatorios(text: str, limit: int = 8) -> List[str]:
    frases = re.split(r"(?<=[.!?])\s+", " ".join((text or "").split()))
    out = []
    for f in frases:
        if _OBLIGATORIO.search(f) and 20 <= len(f) <= 400 and f not in out:
            out.append(f)
        if len(out) >= limit:
            break
    return out


def _mes(fecha: str) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(fecha or ""))
    meses = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
             "septiembre", "octubre", "noviembre", "diciembre")
    return f"{int(m.group(3))} de {meses[int(m.group(2)) - 1]}" if m and 1 <= int(m.group(2)) <= 12 else ""


def apply_seguimiento_prefix(edition: "Edition", by_id: Dict[str, Tuple[str, AnalyzedItem]]) -> None:
    """2 dic: el Intent Token tenía la marca en la entrada y no en la nota. Toda nota con
    seguimiento CONFIRMADO por la continuidad abre con «Seguimiento del D de mes:»."""
    for note in edition.notas:
        par = by_id.get(note.item_id)
        seg = _seguimiento(par[1]) if par else None
        if not seg or not seg.get("confirmado") or (note.que_paso or "").lower().startswith("seguimiento"):
            continue
        cuando = _mes(seg.get("fecha_original"))
        if cuando:
            note.que_paso = _clip_sentence(f"Seguimiento del {cuando}: {note.que_paso}", QUE_PASO_VERIFICADO)


def candidates_context(candidates: Iterable[Tuple[str, AnalyzedItem]]) -> str:
    records = []
    for category, a in candidates:
        it = a.item
        records.append({
            "id": it.id,
            "categoria": category,
            "fuente": it.source,
            "tipo_fuente": it.source_type,
            "titulo": it.title,
            "url": it.url,
            "publicado": it.published,
            "resumen_triage": _clip(a.summary, 600),
            "puntaje_triage": a.importance_score,
            "seguimiento": _seguimiento(a),
            "contenido": source_text(it, CONTENT_CLIP),
        })
    return json.dumps(records, ensure_ascii=False, indent=1)


def _parse(content: str, required: Tuple[str, ...]) -> Dict[str, Any]:
    return json.loads(extract_json_str(content, required_keys=required))


def parse_notes(content: str, by_id: Dict[str, Tuple[str, AnalyzedItem]], max_notes: int) -> Edition:
    """Validate the editor's JSON into an Edition; drop anything malformed."""
    data = _parse(content, ("notas",))
    edition = Edition(titular=_clip(str(data.get("titular") or ""), 160))
    for raw in data.get("notas") or []:
        nota = _build_note(raw, by_id)
        if nota is None or any(n.item_id == nota.item_id for n in edition.notas):
            continue
        edition.notas.append(nota)
        if len(edition.notas) >= max_notes:
            break
    return edition


def _build_note(raw: Any, by_id: Dict[str, Tuple[str, AnalyzedItem]]) -> Optional[EditionNote]:
    if not isinstance(raw, dict):
        return None
    item_id = str(raw.get("id") or "")
    if item_id not in by_id:
        return None
    senal = str(raw.get("senal") or "").strip().lower()
    que_paso = _clip_sentence(raw.get("que_paso"), 900)
    por_que = _clip_sentence(raw.get("por_que_importa"), 900)
    titulo = _clip(raw.get("titulo"), 180)
    if senal not in SIGNALS or not (que_paso and por_que and titulo):
        logger.warning("Nota descartada por formato inválido: %s", item_id)
        return None
    pregunta = _clip(raw.get("pregunta_de_fondo"), 300) or None
    category, analyzed = by_id[item_id]
    origin = note_origin(analyzed.item)
    return EditionNote(
        item_id=item_id, category=category, title=titulo, que_paso=que_paso,
        por_que_importa=por_que, senal=senal, pregunta_de_fondo=pregunta, **origin,
    )


def _nota_es_latinoamerica(n: EditionNote, by_id: Dict[str, Tuple[str, AnalyzedItem]]) -> bool:
    from generators.region import is_latinoamerica
    if n.item_id in by_id and _es_latinoamerica(by_id[n.item_id][1]):
        return True
    return is_latinoamerica({"url": n.url, "source": n.source, "title": n.title, "que_paso": n.que_paso})


def apply_latam_slot(edition: Edition, content: str, reserva_id: Any,
                     by_id: Dict[str, Tuple[str, AnalyzedItem]], max_notes: int) -> bool:
    """Mete la nota de reserva de Latinoamérica si ninguna nota es de la región.
    Devuelve True si cambió la edición."""
    if any(_nota_es_latinoamerica(n, by_id) for n in edition.notas):
        logger.info("Lugar de Latinoamérica: ya hay nota de la región; la reserva no entra")
        return False
    try:
        raw = _parse(content, ("notas",)).get("nota_reserva")
    except Exception:  # noqa: BLE001
        raw = None
    permitidos = {reserva_id} if isinstance(reserva_id, str) else set(reserva_id)
    nota = _build_note(raw, by_id)
    if nota is None or nota.item_id not in permitidos:
        logger.warning("Lugar de Latinoamérica: el redactor no devolvió una nota_reserva válida para %s", reserva_id)
        return False
    if len(edition.notas) < max_notes:
        edition.notas.append(nota)
        logger.info("Lugar de Latinoamérica: %r entra como nota %d", nota.title[:90], len(edition.notas))
        return True
    rango = {"baja": 0, "media": 1}
    cambiables = [n for n in edition.notas[1:] if n.senal in rango]
    if not cambiables:
        logger.info("Lugar de Latinoamérica: todas las notas son de señal alta; la reserva no entra")
        return False
    def puntaje(n: EditionNote) -> float:
        return float(by_id[n.item_id][1].importance_score or 0) if n.item_id in by_id else 0.0
    # 16 dic: no sale una nota con más puntaje que la reserva (Emirates NBD, 80, salió por La Paz, 74).
    cambiables = [n for n in cambiables if puntaje(n) <= puntaje(nota)]
    if not cambiables:
        logger.info("Lugar de Latinoamérica: la reserva (%.0f) tiene menos puntaje que las notas cambiables; no entra",
                    puntaje(nota))
        return False
    sale = min(cambiables, key=lambda n: (rango[n.senal], puntaje(n)))
    i = edition.notas.index(sale)
    edition.notas[i] = nota
    logger.info("Lugar de Latinoamérica: %r (%.0f) reemplaza a %r (%s, %.0f)", nota.title[:90],
                puntaje(nota), sale.title[:90], sale.senal, puntaje(sale))
    return True


def note_origin(it: Any) -> Dict[str, Any]:
    """URL, fuente, fecha y vía de una nota.

    - Un post de redes que difunde un artículo enlaza al artículo y lleva la fecha
      del artículo (si se pudo leer; si no, ninguna). El post queda como vía, con
      su propia fecha: publicación y descubrimiento no se mezclan.
    - Un preprint de arXiv lleva su fecha de envío; si la API no la dio, la del
      anuncio, marcada como tal.
    - La fuente va con nombre legible (generators/source_names.py).
    """
    meta = it.metadata if isinstance(getattr(it, "metadata", None), dict) else {}
    out: Dict[str, Any] = {"url": it.url, "source": clean_source(it.source),
                           "published": it.published, "via": None, "fecha_tipo": "publicacion"}
    original = meta.get("enlace_original") or ""
    if it.source_type in ("bluesky", "mastodon", "hackernews") and original.startswith(("http://", "https://")):
        quien = meta.get("author_display_name") or (it.author or "").lstrip("@")
        out["via"] = {"source": f"{it.source} ({quien})" if quien else it.source,
                      "url": it.url, "published": it.published or ""}
        out["url"], out["source"] = original, _host_name(original)
        out["published"] = meta.get("fecha_original") or ""
    if it.source_type == "arxiv":
        if meta.get("enviado"):
            out["published"] = meta["enviado"]
        else:
            out["fecha_tipo"] = "anuncio"
    return out


def _host_name(url: str) -> str:
    from urllib.parse import urlparse
    host = urlparse(url).netloc.lower().removeprefix("www.")
    return clean_source(host) if host else url


def apply_fact_check(edition: Edition, content: str) -> Edition:
    """Apply verdicts: keep verified, replace corrected text, drop the rest.

    A note the checker did not mention is kept as ``sin_verificar``.
    """
    data = _parse(content, ("revisiones",))
    verdicts = {str(r.get("id")): r for r in data.get("revisiones") or [] if isinstance(r, dict)}
    kept = []
    for note in edition.notas:
        review = verdicts.get(note.item_id)
        if not review:
            kept.append(note)
            continue
        verdict = str(review.get("veredicto") or "").strip().lower()
        note.nota_verificacion = _clip(review.get("motivo"), 400)
        if verdict == "descartar":
            logger.info("Verificación: nota descartada %s (%s)", note.item_id, note.nota_verificacion)
            edition.descartadas.append({"id": note.item_id, "titulo": note.title,
                                        "motivo": note.nota_verificacion})
            continue
        if verdict == "corregida":
            for field_name in ("que_paso", "por_que_importa", "pregunta_de_fondo", "titulo"):
                new = review.get(field_name)
                if isinstance(new, str) and new.strip():
                    target = "title" if field_name == "titulo" else field_name
                    setattr(note, target, _clip_sentence(
                        new, QUE_PASO_VERIFICADO if target == "que_paso" else 900))
            senal = str(review.get("senal") or "").strip().lower()
            if senal in SIGNALS:
                note.senal = senal
            note.verificacion = "corregida"
        elif verdict == "verificada":
            note.verificacion = "verificada"
        kept.append(note)
    edition.notas = kept
    return edition


def fact_check_context(edition: Edition, by_id: Dict[str, Tuple[str, AnalyzedItem]]) -> str:
    records = []
    for note in edition.notas:
        it = by_id[note.item_id][1].item
        records.append({
            "id": note.item_id,
            "nota": {
                "titulo": note.title, "que_paso": note.que_paso,
                "por_que_importa": note.por_que_importa,
                "pregunta_de_fondo": note.pregunta_de_fondo, "senal": note.senal,
            },
            "fuente": {
                "nombre": it.source, "titulo": it.title, "url": it.url,
                "publicado": it.published, "texto": source_text(it, CONTENT_CLIP * 2),
                "datos_obligatorios": datos_obligatorios(source_text(it, CONTENT_CLIP * 2)),
            },
            "seguimiento": _seguimiento(by_id[note.item_id][1]),
        })
    return json.dumps(records, ensure_ascii=False, indent=1)


# --------------------------------------------------------------------------
# Fase 4.4: coherencia de los textos derivados con las correcciones
# --------------------------------------------------------------------------

TITULAR_FIELD = "titular"
_MD_LINK = re.compile(r"\]\(([^)\s]+)\)")


def needs_coherence(edition: Edition) -> bool:
    # 23 nov (revisión de Instinct, P2): también sin correcciones. El resumen de
    # Noticias afirmó "hallaron y explotaron un día cero" donde la nota verificada
    # y la fuente decían "aparente"; la coherencia ahora revisa el nivel de certeza
    # contra las notas verificadas (Haiku, una llamada corta).
    return bool(edition.notas) or bool(edition.descartadas)


_INTERNAL_ID = re.compile(r"#item-([0-9a-fA-F]{6,})")
LINKED_MAX = 70
LINKED_CLIP = 1200


_URL = re.compile(r"https?://\S+")
_HN_POINTS = re.compile(r"\d+\s+puntos?\s+y\s+\d+\s+comentarios?[^\n]*|\d+\s+points?\b[^\n]*", re.I)
_IETF_TRAMITE = re.compile(
    r"new version available|request for posting confirmation|posting confirmation emailed|"
    r"review by \w+ completed|last call review|iesg evaluation|state changed", re.I)
# 30 nov: el avance de RSS de BleepingComputer sobre pCloud, una publicación de Bluesky
# con título y URL y un envío de Hacker News pasaban de 120 caracteres y contaban como
# texto leído; el resumen convirtió "intentos" en "accesos". Un texto real tiene más.
SOLO_AVISO_MIN = 400


def _solo_aviso(text: str, title: str = "") -> bool:
    """True si el radar solo vio un aviso, un titular o un avance, no el contenido."""
    t = (text or "").strip()
    if _IETF_TRAMITE.search(t[:300]):
        return True
    t = _URL.sub(" ", t)
    t = _HN_POINTS.sub(" ", t)
    t = t.replace("[...]", " ").replace("[…]", " ")
    if title:
        t = t.replace(title.strip(), " ")
    return len(" ".join(t.split())) < SOLO_AVISO_MIN


def linked_entries(derived: Dict[str, str], linked: Optional[Dict[str, Tuple[str, AnalyzedItem]]]) -> List[Dict[str, Any]]:
    """Las entradas que enlazan los textos: lo que el resumen afirma debe estar ahí."""
    if not linked:
        return []
    seen: List[str] = []
    for text in derived.values():
        for iid in _INTERNAL_ID.findall(text or ""):
            if iid in linked and iid not in seen:
                seen.append(iid)
    out = []
    for iid in seen[:LINKED_MAX]:
        cat, a = linked[iid]
        it = a.item
        cont = getattr(a, "continuation", None)
        content = source_text(it, LINKED_CLIP)
        out.append({
            "id": iid, "categoria": cat, "titulo": _clip(getattr(a, "titulo", "") or it.title, 300),
            "titulo_original": _clip(it.title, 300),
            # 30 nov: "SCM feed for Latest" llegó crudo y el resumen escribió «SCM».
            "medio": display_source(it.source or "", it.url or ""),
            "autor": clean_author(it.author, it.source or ""),
            "fecha": str(it.published)[:10], "resumen_del_analisis": _clip(a.summary, 600),
            "texto": content,
            "solo_aviso": _solo_aviso(it.content, it.title),
            "seguimiento": ({"tipo": getattr(cont, "continuation_type", ""),
                             "fecha_original": getattr(cont, "original_date", "")} if cont else
                            ({"tipo": "posible", "fecha_original": (_seguimiento(a) or {}).get("fecha_original"),
                              "titulo_original": (_seguimiento(a) or {}).get("titulo_original")}
                             if _seguimiento(a) else None)),
        })
    return out


def coherence_context(edition: Edition, by_id: Dict[str, Tuple[str, AnalyzedItem]],
                      derived: Dict[str, str],
                      linked: Optional[Dict[str, Tuple[str, AnalyzedItem]]] = None) -> str:
    corrections = []
    for note in edition.notas:
        if note.verificacion != "corregida":
            continue
        it = by_id[note.item_id][1].item if note.item_id in by_id else None
        corrections.append({
            "id": note.item_id, "veredicto": "corregida", "motivo": note.nota_verificacion,
            "nota_corregida": {"titulo": note.title, "que_paso": note.que_paso,
                               "por_que_importa": note.por_que_importa},
            "fuente": source_text(it, CONTENT_CLIP * 2) if it else "",
        })
    for d in edition.descartadas:
        it = by_id[d.get("id", "")][1].item if d.get("id") in by_id else None
        corrections.append({
            "id": d.get("id"), "veredicto": "descartada", "motivo": d.get("motivo", ""),
            "titulo_descartado": d.get("titulo", ""),
            "fuente": source_text(it, CONTENT_CLIP * 2) if it else "",
        })
    referencias = []
    for n in edition.notas:
        if n.verificacion != "verificada":
            continue
        it = by_id[n.item_id][1].item if n.item_id in by_id else None
        referencias.append({"id": n.item_id, "titulo": n.title, "que_paso": n.que_paso,
                            "fuente": source_text(it, CONTENT_CLIP * 2) if it else ""})
    textos = {TITULAR_FIELD: edition.titular, **derived}
    return json.dumps({"correcciones": corrections, "notas_verificadas": referencias,
                       "entradas_enlazadas": linked_entries(derived, linked),
                       "textos": {k: v for k, v in textos.items() if v}},
                      ensure_ascii=False, indent=1)


def parse_coherence(content: str, texts: Dict[str, str]) -> List[Dict[str, str]]:
    """Keep only edits that are safe to apply verbatim.

    ``antes`` must appear exactly once in its field, and ``despues`` must keep
    every internal link that ``antes`` had (the summaries are full of links).
    """
    data = _parse(content, ("ajustes",))
    edits: List[Dict[str, str]] = []
    for raw in data.get("ajustes") or []:
        if not isinstance(raw, dict):
            continue
        campo, antes, despues = (str(raw.get(k) or "") for k in ("campo", "antes", "despues"))
        text = texts.get(campo, "")
        if not antes.strip() or not despues.strip() or antes == despues:
            continue
        if text.count(antes) != 1:
            logger.warning("Coherencia: ajuste ignorado en %s (el texto original no aparece una vez)", campo)
            continue
        perdidos = set(_MD_LINK.findall(antes)) - set(_MD_LINK.findall(despues))
        if perdidos:
            # 9 dic: la corrección buena de HashiCorp se descartó aquí y no se supo por
            # qué. Se registra qué enlace perdía y el texto, para diagnosticarlo.
            logger.warning("Coherencia: ajuste ignorado en %s (perdía enlaces: %s) · antes=%r · despues=%r",
                           campo, ", ".join(sorted(perdidos)), antes[:300], despues[:300])
            continue
        if len(despues) > max(2 * len(antes), len(antes) + 300):
            logger.warning("Coherencia: ajuste ignorado en %s (reescribía de más) · antes=%r · despues=%r",
                           campo, antes[:300], despues[:300])
            continue
        edits.append({"campo": campo, "antes": antes, "despues": despues,
                      "motivo": _clip(raw.get("motivo"), 200)})
    return edits


def apply_edits(texts: Dict[str, str], edits: Iterable[Dict[str, str]]) -> Dict[str, str]:
    """Return a copy of ``texts`` with each edit applied once (if it still matches)."""
    out = dict(texts)
    for e in edits:
        text = out.get(e.get("campo", ""))
        if text is not None and text.count(e["antes"]) == 1:
            out[e["campo"]] = text.replace(e["antes"], e["despues"], 1)
    return out


async def reconcile_derived(
    async_client: Any,
    prompt_accessor: Any,
    edition: Edition,
    by_id: Dict[str, Tuple[str, AnalyzedItem]],
    derived: Dict[str, str],
    target_date: str,
    max_notes: int = 8,
    linked: Optional[Dict[str, Tuple[str, AnalyzedItem]]] = None,
) -> Edition:
    """Fase 4.4: verificación del resumen. Never raises: on failure the derived texts
    stay as they were.

    27 nov: casi todas las correcciones posteriores (48 el 27 nov) estaban en el
    resumen ejecutivo y los temas, no en las notas. Ahora esta fase revisa cada frase
    con enlace contra la entrada que enlaza (cifras, fechas, "según X", seguimientos,
    borradores vistos solo por su aviso), con Opus y con el texto de esas entradas."""
    if not derived or not needs_coherence(edition):
        return edition
    prompt = _prompt(prompt_accessor, "edition_coherence", target_date, max_notes)
    if not prompt:
        edition.degradations.append("coherencia: falta orchestration.edition_coherence")
        return edition
    nonce = new_fence_nonce()
    try:
        with attempt_timeout(_edition_timeout()):
            response = await async_client.call_with_thinking(
                messages=[{"role": "user", "content": build_fenced_user_message(
                    coherence_context(edition, by_id, derived, linked), nonce,
                    task_line="Revisa los textos cercados contra las notas y las entradas que "
                              "enlazan, según tus instrucciones de sistema.")}],
                system=build_hardened_system(prompt, nonce),
                # 2 dic: STANDARD iba a Haiku (agents/model_roles.py manda todo perfil
                # <= STANDARD al modelo ligero). DEEP va a Opus, y desde el 2 dic DEEP
                # es effort "xhigh" (agents/llm_client.py: BUDGET_TO_EFFORT).
                profile=ThinkingLevel.DEEP,
                caller="orchestrator.edition_coherence",
            )
        texts = {TITULAR_FIELD: edition.titular, **derived}
        edits = parse_coherence(response.content, texts)
    except Exception as e:  # noqa: BLE001
        logger.error("Coherencia de la edición falló: %s", e)
        edition.degradations.append(f"coherencia: falló ({type(e).__name__}); resúmenes sin ajustar")
        return edition
    for e in edits:
        logger.info("Coherencia: %s · %s", e["campo"], e.get("motivo") or "ajuste")
    edition.titular = apply_edits({TITULAR_FIELD: edition.titular},
                                  [e for e in edits if e["campo"] == TITULAR_FIELD])[TITULAR_FIELD]
    edition.ajustes = [e for e in edits if e["campo"] != TITULAR_FIELD]
    return edition


# --------------------------------------------------------------------------
# Fase 4.45: editor final con el texto completo de las fuentes (4 dic)
# --------------------------------------------------------------------------
# Las siete ediciones del 23 nov al 4 dic necesitaron parche, y casi todo lo que
# corrigió el parche lo encontró la verificación posterior, que lee el texto
# completo de cada fuente. Aquí se hace lo mismo ANTES de publicar: se baja el
# texto de cada entrada enlazada y Opus revisa titular, resúmenes, temas y notas.
EDITOR_CLIP = 6000
EDITOR_MAX_ENTRIES = 40
NOTE_FIELDS = ("title", "que_paso", "por_que_importa", "pregunta_de_fondo")


def editor_texts(edition: "Edition", derived: Dict[str, str]) -> Dict[str, str]:
    texts = {TITULAR_FIELD: edition.titular or "", **(derived or {})}
    for n in edition.notas:
        for f in NOTE_FIELDS:
            v = getattr(n, f, "") or ""
            if v:
                texts[f"nota:{n.item_id}:{f}"] = v
    return {k: v for k, v in texts.items() if v}


def editor_entries(texts: Dict[str, str], edition: "Edition",
                   linked: Dict[str, Tuple[str, AnalyzedItem]]) -> List[Tuple[str, AnalyzedItem]]:
    """Entradas a revisar: las de las notas primero, luego las que enlazan los textos."""
    ids: List[str] = [n.item_id for n in edition.notas]
    for k in [TITULAR_FIELD, "executive_summary"] + sorted(t for t in texts if t not in (TITULAR_FIELD, "executive_summary")):
        for iid in _INTERNAL_ID.findall(texts.get(k, "")):
            ids.append(iid)
    out, seen = [], set()
    for iid in ids:
        if iid in linked and iid not in seen:
            seen.add(iid)
            out.append(linked[iid])
    return out[:EDITOR_MAX_ENTRIES]


def edition_fused() -> bool:
    """9 dic (paso 4 del plan, en prueba con replay): coherencia (4.4) y editor final
    (4.45) en una sola pasada con el texto completo de las fuentes."""
    return os.getenv("EDITION_FUSED", "0") == "1"


FUSED_ADDENDUM = (
    "\n\nModo fusionado: esta pasada sustituye también a la revisión de coherencia. "
    "Además de revisar cada texto contra el texto completo de sus fuentes, lleva a "
    "titular, resumen ejecutivo, resúmenes y temas cada corrección de la verificación de "
    "notas (lista «correcciones»): si una nota se corrigió o se descartó, ningún otro texto "
    "puede seguir afirmando lo que la verificación quitó. La sección «Lo principal» del "
    "resumen ejecutivo debe tratar la historia del titular; si trata otra, corrígela. "
    "Al reescribir una frase, conserva todos sus enlaces internos (cada «](…)»): un ajuste "
    "que pierde un enlace se descarta. Si el texto de una fuente trae «[Publicación]» y "
    "«[Página enlazada]», una afirmación que está en cualquiera de los dos no se borra por "
    "«la fuente no lo dice»: se atribuye a quien la dijo."
)


def editor_corrections(edition: "Edition", by_id: Dict[str, Tuple[str, AnalyzedItem]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for n in edition.notas:
        if n.verificacion == "corregida":
            out.append({"id": n.item_id, "veredicto": "corregida", "motivo": n.nota_verificacion,
                        "nota_corregida": {"titulo": n.title, "que_paso": n.que_paso}})
    for d in edition.descartadas:
        out.append({"id": d.get("id"), "veredicto": "descartada", "motivo": d.get("motivo", ""),
                    "titulo_descartado": d.get("titulo", "")})
    return out


def _editor_text(cat: str, a: AnalyzedItem, full: Optional[str]) -> str:
    """11 dic: en una entrada de Redes que enlaza un artículo, el texto completo es el del
    artículo y se perdía el de la publicación (Cimpanu decía que HashiCorp suspendió
    Terraform Cloud; el blog enlazado, no). El editor recibe los dos."""
    content = a.item.content or ""
    if full and _fetch_url(cat, a) != (a.item.url or "") and content.strip():
        via = _clip(content, 1500)
        return f"[Publicación] {via}\n\n[Página enlazada] " + _clip(full, max(1000, EDITOR_CLIP - len(via)))
    if not full:
        return _clip(_con_grupo(a.item, content, EDITOR_CLIP), EDITOR_CLIP)
    return _clip(full, EDITOR_CLIP)


def editor_context(texts: Dict[str, str], entries: List[Tuple[str, AnalyzedItem]],
                   correcciones: Optional[List[Dict[str, Any]]] = None) -> str:
    fuentes = []
    for cat, a in entries:
        it = a.item
        meta = it.metadata if isinstance(it.metadata, dict) else {}
        full = meta.get("texto_completo")
        seg = _seguimiento(a)
        cont = getattr(a, "continuation", None)
        fuentes.append({
            "id": it.id, "categoria": cat,
            "titulo": _clip(it.title, 300),
            "medio": display_source(it.source or "", it.url or ""),
            "autor": clean_author(it.author, it.source or ""),
            "fecha": str(it.published)[:10],
            "texto_completo": bool(full),
            "texto": _editor_text(cat, a, full),
            "solo_aviso": (not full) and _solo_aviso(it.content, it.title),
            "seguimiento": ({"tipo": getattr(cont, "continuation_type", ""),
                             "fecha_original": getattr(cont, "original_date", "")} if cont else
                            ({"tipo": "posible", **seg} if seg else None)),
        })
    data: Dict[str, Any] = {"textos": texts, "fuentes": fuentes}
    if correcciones is not None:
        data["correcciones"] = correcciones
    return json.dumps(data, ensure_ascii=False, indent=1)


def apply_editor(edition: "Edition", edits: List[Dict[str, str]]) -> List[Dict[str, str]]:
    """Aplica en la edición los ajustes del titular y las notas; devuelve los de los resúmenes."""
    notas = {n.item_id: n for n in edition.notas}
    resto = []
    for e in edits:
        campo = e["campo"]
        if campo == TITULAR_FIELD:
            edition.titular = apply_edits({campo: edition.titular}, [e])[campo]
        elif campo.startswith("nota:"):
            _, iid, f = campo.split(":", 2)
            n = notas.get(iid)
            if n is not None and f in NOTE_FIELDS:
                nuevo = apply_edits({campo: getattr(n, f, "") or ""}, [e])[campo]
                setattr(n, f, nuevo)
                if n.verificacion == "verificada":
                    n.verificacion = "corregida"
        else:
            resto.append(e)
    return resto


async def final_edit(
    async_client: Any,
    prompt_accessor: Any,
    edition: "Edition",
    derived: Dict[str, str],
    target_date: str,
    max_notes: int = 8,
    linked: Optional[Dict[str, Tuple[str, AnalyzedItem]]] = None,
    by_id: Optional[Dict[str, Tuple[str, AnalyzedItem]]] = None,
) -> "Edition":
    """Never raises; on failure the edition stays as the coherence phase left it."""
    fused = edition_fused()
    if os.getenv("EDITION_EDITOR", "1") == "0" or not edition.notas or not linked:
        return edition
    prompt = _prompt(prompt_accessor, "edition_editor", target_date, max_notes)
    if not prompt:
        edition.degradations.append("editor final: falta orchestration.edition_editor")
        return edition
    if fused:
        prompt = prompt + FUSED_ADDENDUM
    current = apply_edits(dict(derived or {}), edition.ajustes)
    texts = editor_texts(edition, current)
    entries = editor_entries(texts, edition, linked)
    try:
        await enrich_full_text(entries, force=True)
    except Exception as e:  # noqa: BLE001
        logger.warning("Editor final: no se pudo bajar el texto completo (%s)", e)
    nonce = new_fence_nonce()
    try:
        with attempt_timeout(_edition_timeout()):
            response = await async_client.call_with_thinking(
                messages=[{"role": "user", "content": build_fenced_user_message(
                    editor_context(texts, entries,
                                   editor_corrections(edition, by_id or {}) if fused else None), nonce,
                    task_line="Revisa los textos cercados contra el texto completo de sus fuentes, "
                              "según tus instrucciones de sistema.")}],
                system=build_hardened_system(prompt, nonce),
                profile=ThinkingLevel.DEEP,
                caller="orchestrator.edition_editor",
                full_output_budget=True,
            )
        edits = parse_coherence(response.content, texts)
    except Exception as e:  # noqa: BLE001
        logger.error("Editor final falló: %s", e)
        edition.degradations.append(f"editor final: falló ({type(e).__name__}); se publica sin su revisión")
        return edition
    for e in edits:
        logger.info("Editor final: %s · %s", e["campo"], e.get("motivo") or "ajuste")
    edition.ajustes = list(edition.ajustes or []) + apply_editor(edition, edits)
    logger.info("Editor final: %d ajuste(s) con %d fuentes (%d con texto completo)", len(edits), len(entries),
                sum(1 for _, a in entries if isinstance(a.item.metadata, dict) and a.item.metadata.get("texto_completo")))
    return edition


async def build_edition(
    async_client: Any,
    prompt_accessor: Any,
    category_reports: Dict[str, CategoryReport],
    target_date: str,
    grounding: Optional[str] = None,
    max_notes: int = 8,
    derived: Optional[Dict[str, str]] = None,
) -> Edition:
    """Write the edition's notes, verify them and reconcile the derived texts.

    ``derived`` maps field names (``executive_summary``, ``resumen:news``,
    ``tema:0``…) to the texts written before the notes; the edits for them come
    back in ``edition.ajustes``. Never raises; degrades instead.
    """
    candidates = collect_candidates(category_reports)
    completar_grupos(category_reports, [a for _, a in candidates] + contexto_candidates(category_reports))
    if not candidates:
        return Edition(degradations=["notas: no hubo candidatos"])
    by_id = {a.item.id: (cat, a) for cat, a in candidates}
    await enrich_full_text(candidates)

    notes_prompt = _prompt(prompt_accessor, "edition_notes", target_date, max_notes)
    if not notes_prompt:
        return Edition(degradations=["notas: falta orchestration.edition_notes en prompts.yaml"])

    reservas = latam_reserves(candidates) if latam_fijo() else []
    task_line = ("Escribe las notas de la edición a partir de los candidatos cercados, "
                 "según tus instrucciones de sistema.")
    if reservas:
        ids = ", ".join(a.item.id for a in reservas)
        logger.info("Lugar de Latinoamérica: opciones %s", "; ".join(
            f"{a.item.id} ({a.importance_score or 0:.0f}) {(a.item.title or '')[:70]!r}" for a in reservas))
        task_line += (f" Además, en la clave \"nota_reserva\" del mismo JSON, escribe con el mismo formato "
                      f"(un objeto con id, titulo, que_paso, por_que_importa, pregunta_de_fondo y senal) la nota "
                      f"de UNO de estos candidatos de Latinoamérica: {ids}. Elige el que mejor pase la regla de "
                      f"entrada para un lector profesional (una regulación, un estándar, un incidente con "
                      f"ángulo de identidad pesa más que una alerta de consumo), aunque no lo elijas entre tus "
                      f"notas; no lo repitas en \"notas\". El código decide si entra.")
    ctx = contexto_candidates(category_reports) if contexto_on() else []
    if ctx:
        logger.info("El contexto: candidatas %s", "; ".join(
            f"{a.item.id} ({a.item.metadata.get('medios_distintos')} medios, {a.importance_score or 0:.0f})" for a in ctx))
        task_line += (" Además, en la clave \"contexto\" del mismo JSON (sección «El contexto»): de los candidatos con "
                      "\"candidato_contexto\": true que NO uses como nota, elige hasta 3 que tengan un ángulo indirecto "
                      "pero plausible sobre en quién o en qué confiamos (identidad, verificación, acceso, fraude, "
                      "delegación). Para cada uno, un objeto {id, que_paso, pregunta}: que_paso es UNA frase atribuida "
                      "(«Según …»), de 220 caracteres o menos, solo con lo que dice su contenido; pregunta es UNA "
                      "pregunta para la identidad, de 160 caracteres o menos, sin afirmar efectos. Si ninguno tiene ese "
                      "ángulo, devuelve una lista vacía. Los candidatos con \"solo_contexto\": true no pueden ser notas.")
    nonce = new_fence_nonce()
    try:
        with attempt_timeout(_edition_timeout()):
            response = await async_client.call_with_thinking(
                messages=[{"role": "user", "content": build_fenced_user_message(
                    _contexto_context(candidates, ctx) if ctx else candidates_context(candidates), nonce,
                    task_line=task_line)}],
                system=build_hardened_system(notes_prompt, nonce, grounding=grounding),
                profile=ThinkingLevel.DEEP,
                caller="orchestrator.edition_notes",
                full_output_budget=True,
            )
        edition = parse_notes(response.content, by_id, max_notes)
        if reservas and edition.notas:
            apply_latam_slot(edition, response.content, [a.item.id for a in reservas], by_id, max_notes)
        if ctx and edition.notas:
            apply_contexto(edition, response.content, ctx, derived or {}, target_date)
    except Exception as e:  # noqa: BLE001
        logger.error("Notas de la edición fallaron: %s", e)
        return Edition(degradations=[f"notas: falló la redacción ({type(e).__name__})"])

    if not edition.notas:
        edition.degradations.append("notas: el editor no devolvió notas válidas")
        return edition

    check_prompt = _prompt(prompt_accessor, "edition_fact_check", target_date, max_notes)
    if not check_prompt:
        edition.degradations.append("verificación: falta orchestration.edition_fact_check")
        return edition
    nonce = new_fence_nonce()
    try:
        with attempt_timeout(_edition_timeout()):
            response = await async_client.call_with_thinking(
                messages=[{"role": "user", "content": build_fenced_user_message(
                    fact_check_context(edition, by_id), nonce,
                    task_line="Verifica cada nota contra el texto de su fuente, según tus "
                              "instrucciones de sistema.")}],
                system=build_hardened_system(check_prompt, nonce),
                profile=ThinkingLevel.DEEP,
                caller="orchestrator.edition_fact_check",
                full_output_budget=True,
            )
        edition = apply_fact_check(edition, response.content)
        apply_seguimiento_prefix(edition, by_id)
    except Exception as e:  # noqa: BLE001
        logger.error("Verificación de notas falló: %s", e)
        edition.degradations.append(f"verificación: falló ({type(e).__name__}); notas sin verificar")
        return edition
    linked = {a.item.id: (cat, a) for cat, report in (category_reports or {}).items()
              for a in (getattr(report, "all_items", None) or [])}
    choose_headline(edition, by_id)
    if edition_fused() and os.getenv("EDITION_EDITOR", "1") != "0":
        logger.info("Modo fusionado: coherencia y editor final en una sola pasada")
    else:
        edition = await reconcile_derived(async_client, prompt_accessor, edition, by_id,
                                          derived or {}, target_date, max_notes, linked=linked)
    edition = await final_edit(async_client, prompt_accessor, edition, derived or {},
                               target_date, max_notes, linked=linked, by_id=by_id)
    align_principal(edition, derived or {}, target_date)
    return edition


_PRINCIPAL = "#### Lo principal\n"
_CAMBIA = "\n\n#### Lo que cambia\n"


def align_principal(edition: "Edition", derived: Dict[str, str], target_date: str) -> bool:
    """«Lo principal» trata la nota del titular, en código (16 dic: el titular por
    cobertura pasó a Redsys y «Lo principal» siguió con vCenter; el ajuste del editor se
    descartó por largo). El texto anterior pasa, entero y con sus enlaces, a la primera
    viñeta de «Lo que cambia». Devuelve True si agregó el ajuste."""
    if not edition.notas or "executive_summary" not in (derived or {}):
        return False
    texto = apply_edits(dict(derived), edition.ajustes).get("executive_summary", "")
    i = texto.find(_PRINCIPAL)
    j = texto.find(_CAMBIA, i + 1) if i >= 0 else -1
    if i < 0 or j < 0:
        logger.warning("Lo principal: el resumen no tiene las secciones esperadas; no se alinea")
        return False
    cuerpo = texto[i + len(_PRINCIPAL):j].strip()
    nota = edition.notas[0]
    if f"#item-{nota.item_id}" in cuerpo or not cuerpo:
        return False
    enlace = f"/?date={target_date}&category={nota.category}#item-{nota.item_id}"
    nuevo = f"[{nota.title}]({enlace}). {_first_sentences(nota.que_paso, 2)}".strip()
    antes = texto[i:j + len(_CAMBIA)]
    despues = f"{_PRINCIPAL}{nuevo}{_CAMBIA}- {cuerpo}\n"
    edition.ajustes = list(edition.ajustes or []) + [{
        "campo": "executive_summary", "antes": antes, "despues": despues,
        "motivo": "«Lo principal» = titular (código)"}]
    logger.info("Lo principal: pasa a la nota del titular %s; el anterior va a «Lo que cambia»", nota.item_id)
    return True


def _first_sentences(texto: str, n: int) -> str:
    partes = re.split(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ«\"(])", (texto or "").strip())
    return " ".join(partes[:n]).strip()



def _medios(a: AnalyzedItem) -> int:
    """Medios distintos que cuentan el hecho de una nota: ella más «También lo cubren»."""
    meta = a.item.metadata if isinstance(a.item.metadata, dict) else {}
    nombres = {display_source(a.item.source or "", a.item.url or "").lower()}
    for otro in meta.get("tambien_en") or []:
        if isinstance(otro, dict):
            nombres.add(display_source(otro.get("source") or "", otro.get("url") or "").lower())
    return max(len({n for n in nombres if n}), int(meta.get("medios_distintos") or 0))


def choose_headline(edition: "Edition", by_id: Dict[str, Tuple[str, AnalyzedItem]]) -> None:
    """Paso 5 del plan (decisión del 4 dic): el titular lo elige el código. Entre las
    notas de señal alta, abre la que cubren más medios distintos; un seguimiento o un
    paper solo abren si no hay otra nota de señal alta. Si gana otra nota, pasa al
    primer lugar y el titular de la edición pasa a ser su título. ``TITULAR_CODIGO=0``
    deja el orden del modelo."""
    if os.getenv("TITULAR_CODIGO", "1") == "0" or not edition.notas:
        return
    def elegible(n: "EditionNote") -> bool:
        return (n.senal == "alta" and n.category != "research"
                and not (n.que_paso or "").startswith("Seguimiento del"))
    altas = [n for n in edition.notas if elegible(n)] or [n for n in edition.notas if n.senal == "alta"]
    if not altas:
        return
    medios = {n.item_id: _medios(by_id[n.item_id][1]) if n.item_id in by_id else 1 for n in altas}
    orden = {n.item_id: i for i, n in enumerate(edition.notas)}
    ganadora = max(altas, key=lambda n: (medios[n.item_id], -orden[n.item_id]))
    actual = edition.notas[0]
    logger.info("Titular por cobertura: %s", "; ".join(
        f"{n.item_id} {medios[n.item_id]} medio(s)" for n in altas))
    if ganadora is actual:
        return
    edition.notas.remove(ganadora)
    edition.notas.insert(0, ganadora)
    anterior = edition.titular
    edition.titular = ganadora.title
    logger.info("Titular por cobertura: %r (%d medios) pasa a abrir en lugar de %r",
                ganadora.title[:90], medios[ganadora.item_id], anterior[:90])

def _prompt(prompt_accessor: Any, name: str, target_date: str, max_notes: int) -> Optional[str]:
    if prompt_accessor is None:
        return None
    try:
        return prompt_accessor.get_orchestration_prompt(
            name, {"date": target_date, "max_notes": str(max_notes)}
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("Prompt %s no disponible: %s", name, e)
        return None

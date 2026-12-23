"""Revisión de historias con mucha cobertura (Radar de Identidad, 3 dic).

El 2 dic, once medios cubrieron el hallazgo de Anthropic sobre criptografía de
retículos y el triage (Haiku, nota por nota) no le dio más de 50: cada nota se
puntúa sola y que muchos medios cuenten lo mismo no pesaba. Aquí, antes del
ranking:

1. Haiku agrupa los títulos que cuentan el mismo hecho (una llamada barata).
2. Los grupos con ``MIN_FUENTES`` o más medios distintos y puntaje máximo menor
   que ``MAX_PUNTAJE`` pasan a Opus, que los vuelve a puntuar con todo el grupo
   a la vista (una llamada, máximo ``MAX_GRUPOS`` grupos).
3. La nota con mejor puntaje del grupo recibe el puntaje nuevo (si sube) y el
   grupo se devuelve para plegarse como "También lo cubren".

Costo estimado: ~US$0.05–0.15 por edición. ``COVERAGE_REVIEW=0`` lo apaga.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from .prompt_security import build_fenced_user_message, build_hardened_system, new_fence_nonce

logger = logging.getLogger(__name__)

MIN_FUENTES = int(os.getenv("COVERAGE_REVIEW_MIN_SOURCES", "5"))
MAX_PUNTAJE = float(os.getenv("COVERAGE_REVIEW_MAX_SCORE", "60"))
MAX_GRUPOS = int(os.getenv("COVERAGE_REVIEW_MAX_GROUPS", "3"))
MAX_TITULOS = 220


def enabled() -> bool:
    return os.getenv("COVERAGE_REVIEW", "1").lower() not in {"0", "false", "no"}


def _host(url: str) -> str:
    try:
        h = (urlparse(url or "").hostname or "").lower()
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h


def _fuente(item: Any) -> str:
    """Medio de la nota: el dominio (o el nombre de la fuente si no hay URL)."""
    return _host(getattr(item.item, "url", "")) or (getattr(item.item, "source", "") or "").lower()


def _parse_json(text: str) -> Optional[Dict[str, Any]]:
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text or "")
    body = m.group(1) if m else (text or "")
    start = body.find("{")
    if start == -1:
        return None
    try:
        return json.loads(body[start:body.rfind("}") + 1])
    except ValueError:
        return None


AGRUPAR = """Agrupas notas de un radar de noticias sobre identidad digital y confianza.

Recibes una lista de notas (id, medio, título). Devuelve solo los grupos de notas que cuentan EXACTAMENTE el mismo hecho (mismo hallazgo, incidente, anuncio, documento o declaración), aunque estén en idiomas distintos. No agrupes notas que solo comparten tema. Devuelve solo grupos de 3 o más notas.

Devuelve solo JSON:
{"grupos": [{"hecho": "el hecho en una frase", "ids": ["id1", "id2", "id3"]}]}"""

REPUNTUAR = """Eres el editor de un radar en español sobre identidad digital y confianza. Regla de entrada: ¿la noticia cambia cómo decidimos en quién o en qué confiar (personas, máquinas, agentes, proveedores, canales, la criptografía que firma y autentica)?

Estos hechos los cubrieron muchos medios independientes, pero el análisis nota por nota les dio puntaje bajo. Vuelve a puntuar cada hecho (0-100) viendo todo el grupo. La cantidad de medios no basta por sí sola: sube el puntaje solo si el hecho cumple la regla de entrada; si es ruido de mercado, malware genérico o IA sin relación con la confianza, déjalo bajo. Si la afirmación viene de una empresa pero expertos u organismos independientes la evalúan, no la castigues por eso.

Escala: alto (70-100) cambia decisiones de confianza o autenticación; medio (40-69) seguridad con ángulo claro de identidad; bajo (0-39) sin ángulo de identidad o confianza.

Devuelve solo JSON:
{"grupos": [{"grupo": 1, "importance_score": 75, "reasoning": "una frase en español"}]}"""


async def _llamar(client, instrucciones: str, datos: str, profile: int, caller: str, tarea: str) -> Optional[Dict[str, Any]]:
    nonce = new_fence_nonce()
    resp = await client.call_with_thinking(
        messages=[{"role": "user", "content": build_fenced_user_message(datos, nonce, task_line=tarea)}],
        system=build_hardened_system(instrucciones, nonce),
        profile=profile,
        caller=caller,
    )
    return _parse_json(getattr(resp, "content", ""))


def grupos_candidatos(items: Sequence[Any], grupos: Sequence[Sequence[str]]) -> List[Dict[str, Any]]:
    """Grupos con suficientes medios distintos y puntaje bajo, de mayor a menor cobertura."""
    por_id = {it.item.id: it for it in items}
    salida = []
    for ids in grupos:
        miembros = [por_id[i] for i in dict.fromkeys(ids) if i in por_id]
        fuentes = {_fuente(m) for m in miembros if _fuente(m)}
        if len(fuentes) < MIN_FUENTES:
            continue
        mejor = max(miembros, key=lambda m: float(m.importance_score or 0))
        if float(mejor.importance_score or 0) >= MAX_PUNTAJE:
            continue
        salida.append({"miembros": miembros, "fuentes": sorted(fuentes), "mejor": mejor})
    salida.sort(key=lambda g: len(g["fuentes"]), reverse=True)
    return salida[:MAX_GRUPOS]


def aplicar(candidatos: List[Dict[str, Any]], veredictos: Dict[str, Any]) -> List[List[str]]:
    """Sube el puntaje de la mejor nota de cada grupo y devuelve los grupos a plegar."""
    plegar: List[List[str]] = []
    for v in (veredictos or {}).get("grupos") or []:
        try:
            idx = int(v.get("grupo")) - 1
            nuevo = float(v.get("importance_score"))
        except (TypeError, ValueError):
            continue
        if not 0 <= idx < len(candidatos):
            continue
        g = candidatos[idx]
        nuevo = max(0.0, min(100.0, nuevo))
        mejor = g["mejor"]
        viejo = float(mejor.importance_score or 0)
        if nuevo > viejo:
            mejor.importance_score = nuevo
            razon = str(v.get("reasoning") or "").strip()
            mejor.reasoning = (f"[Cobertura amplia: {len(g['fuentes'])} medios] {razon}").strip()
            meta = mejor.item.metadata if isinstance(mejor.item.metadata, dict) else {}
            mejor.item.metadata = meta
            meta["cobertura_amplia"] = {"medios": len(g["fuentes"]), "puntaje_previo": viejo}
            logger.info(f"COVERAGE REVIEW: \"{mejor.item.title}\" {viejo:.0f} -> {nuevo:.0f} ({len(g['fuentes'])} medios)")
        plegar.append([mejor.item.id] + [m.item.id for m in g["miembros"] if m is not mejor])
    return plegar


async def revisar(items: List[Any], client, quick_profile: int, deep_profile: int,
                  excluir=None) -> List[List[str]]:
    """Devuelve los grupos plegables; modifica en sitio el puntaje de las notas revisadas."""
    if not enabled() or not client or not items:
        return []
    elegibles = [it for it in items if not (excluir and excluir(it))]
    lista = [
        {"id": it.item.id, "medio": _fuente(it), "titulo": (getattr(it, "titulo", "") or it.item.title or "")[:160]}
        for it in elegibles[:MAX_TITULOS]
    ]
    if len(lista) < MIN_FUENTES:
        return []
    agrupado = await _llamar(client, AGRUPAR, json.dumps(lista, ensure_ascii=False), quick_profile,
                             "coverage_review.group", "Agrupa las notas de la lista según tus instrucciones.")
    grupos = [g.get("ids") or [] for g in (agrupado or {}).get("grupos") or [] if isinstance(g, dict)]
    # 11 dic (paso 5): todos los grupos del mismo hecho se pliegan, no solo los de
    # puntaje bajo, y cada uno deja su número de medios distintos para elegir el
    # titular. Las copias quedan marcadas para que la zona gris no las suba.
    todos = marcar_grupos(elegibles, grupos)
    candidatos = grupos_candidatos(elegibles, grupos)
    if not candidatos:
        return todos
    contexto = []
    for n, g in enumerate(candidatos, 1):
        contexto.append({
            "grupo": n,
            "medios": g["fuentes"],
            "notas": [
                {"titulo": m.item.title[:200], "medio": _fuente(m), "puntaje": m.importance_score,
                 "resumen": (m.summary or "")[:400], "razon": (m.reasoning or "")[:200]}
                for m in g["miembros"][:8]
            ],
        })
    veredictos = await _llamar(client, REPUNTUAR, json.dumps(contexto, ensure_ascii=False), deep_profile,
                               "coverage_review.rescore", "Vuelve a puntuar los grupos según tus instrucciones.")
    plegar = aplicar(candidatos, veredictos or {})
    vistos = {tuple(sorted(g)) for g in plegar}
    return plegar + [g for g in todos if tuple(sorted(g)) not in vistos]


# 21 dic: el «Week in review» de Help Net entró al grupo de Deloitte y «El contexto» lo
# tomó como una historia de 4 medios. Un resumen semanal no es cobertura de un hecho.
ES_RESUMEN = re.compile(
    r"week in review|weekly (?:recap|roundup|round-up|digest)|what we missed|\bICYMI\b|in other news|"
    r"this week in|resumen semanal|lo m[aá]s destacado de la semana|threatsday|week(?:ly)? wrap|newsletter", re.I)


def es_resumen(item: Any) -> bool:
    return bool(ES_RESUMEN.search(getattr(item.item, "title", "") or ""))


def marcar_grupos(items: Sequence[Any], grupos: Sequence[Sequence[str]]) -> List[List[str]]:
    por_id = {it.item.id: it for it in items}
    salida: List[List[str]] = []
    for ids in grupos:
        miembros = [por_id[i] for i in dict.fromkeys(ids) if i in por_id and not es_resumen(por_id[i])]
        if len(miembros) < 2:
            continue
        fuentes = {_fuente(m) for m in miembros if _fuente(m)}
        mejor = max(miembros, key=lambda m: float(m.importance_score or 0))
        for m in miembros:
            if not isinstance(m.item.metadata, dict):
                m.item.metadata = {}
            m.item.metadata["medios_distintos"] = max(len(fuentes), int(m.item.metadata.get("medios_distintos") or 0))
            if m is not mejor:
                m.item.metadata["copia_de"] = mejor.item.id
        # 21 dic: el texto de los otros medios viaja con la entrada que queda, para cuando
        # ella solo trae la frase del RSS (1Password: SecurityWeek dio 403 y The Register
        # traía el artículo entero).
        mejor.item.metadata["grupo_textos"] = [
            {"fuente": getattr(m.item, "source", "") or _fuente(m), "titulo": m.item.title or "",
             "texto": " ".join(((m.item.metadata or {}).get("texto_completo") or m.item.content or "").split())[:3000]}
            for m in miembros if m is not mejor]
        salida.append([mejor.item.id] + [m.item.id for m in miembros if m is not mejor])
    return salida


# ---------------------------------------------------------------------------
# Zona gris (4 dic): Opus vuelve a ver lo que Haiku dejó entre 50 y 74
# ---------------------------------------------------------------------------
# El 2 dic el hallazgo criptográfico (50), Muse (55) y la ICO (55) quedaron fuera
# con un razonamiento de Haiku que no conectaba el tema con la identidad. Una
# llamada a Opus con las notas de la franja media, solo para subir las que lo
# merecen (nunca baja puntajes). ``ZONA_GRIS=0`` lo apaga.
ZONA_MIN = float(os.getenv("ZONA_GRIS_MIN", "50"))
ZONA_MAX = float(os.getenv("ZONA_GRIS_MAX", "75"))
ZONA_LIMITE = int(os.getenv("ZONA_GRIS_LIMIT", "30"))
ZONA_SUBIDA_MIN = 10.0

ZONA_GRIS = """Eres el editor de un radar en español sobre identidad digital y confianza. Regla de entrada: ¿la noticia cambia cómo decidimos en quién o en qué confiar (personas, máquinas, agentes de IA, proveedores, canales, la criptografía que firma y autentica)?

Un primer filtro automático puntuó estas notas en la franja media (50-74) y a veces no ve el ángulo de identidad: criptografía poscuántica que firma passkeys y tokens, un agente de IA que compra con la cuenta del usuario, un regulador que audita reconocimiento facial, una cartera de identidad de gobierno, un bypass de autenticación en SSO, quién paga un fraude. Revisa cada nota y di qué puntaje merece (0-100).

Escala: alto (75-100) cambia decisiones de confianza, autenticación o acceso, o es un desarrollo de plataforma, estándar o regulador con fecha; medio (50-74) seguridad con ángulo claro de identidad pero menor; bajo (0-49) sin ángulo de identidad o confianza, malware genérico, notas de mercado, guías de trámite.

Sé exigente: la mayoría deben quedarse donde están. Devuelve solo las notas que merecen al menos 10 puntos más que su puntaje actual.

Devuelve solo JSON:
{"subir": [{"id": "id de la nota", "importance_score": 80, "reasoning": "una frase en español"}]}"""


# 14 dic: una regla de regulador o de una empresa observada que entra en vigor en la
# edición (Banxico, pantallas antifraude en SPEI móvil desde el 14 dic) quedó en 55 y
# no llegó al resumen. Esas entradas pasan por la zona gris desde 40 y van primero.
ZONA_VIGENCIA_MIN = float(os.getenv("ZONA_GRIS_VIGENCIA_MIN", "40"))
_VIGENCIA_RE = re.compile(
    r"entr(?:a|ar[aá]|an|ar[aá]n|[oó]) en vigor|a partir (?:de )?(?:hoy|ma[nñ]ana)|"
    r"a partir del? (?:este |el )?(?:pr[oó]ximo )?(?:(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo) )?\d{1,2} de [a-z]+|"
    r"desde (?:el )?\d{1,2} de (?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)|"
    r"takes? effect|comes? into force|effective (?:on|from|as of)", re.I)


def con_vigencia(it: Any) -> bool:
    """Regla de un regulador o empresa observada que dice cuándo entra en vigor."""
    if getattr(it.item, "source_type", "") not in ("regulator", "empresa"):
        return False
    return bool(_VIGENCIA_RE.search(f"{it.item.title or ''} {it.item.content or ''}"))


def candidatas_zona_gris(items: Sequence[Any], excluir=None) -> List[Any]:
    def piso(it: Any) -> float:
        return ZONA_VIGENCIA_MIN if con_vigencia(it) else ZONA_MIN
    zona = [it for it in items
            if piso(it) <= float(it.importance_score or 0) < ZONA_MAX and not (excluir and excluir(it))
            # 11 dic: ni copias de un hecho ya agrupado (7 dic: 3 de 7 subidas eran copias)
            # ni entradas de solo titular (9 dic: Punto Biz de 72 a 82).
            and not (isinstance(it.item.metadata, dict) and it.item.metadata.get("copia_de"))
            and len(" ".join((it.item.content or "").split())) > len(it.item.title or "") + 80]
    zona.sort(key=lambda it: (con_vigencia(it), float(it.importance_score or 0)), reverse=True)
    return zona[:ZONA_LIMITE]


def aplicar_zona_gris(candidatas: Sequence[Any], veredictos: Dict[str, Any]) -> int:
    por_id = {it.item.id: it for it in candidatas}
    subidas = 0
    for v in (veredictos or {}).get("subir") or []:
        if not isinstance(v, dict):
            continue
        it = por_id.get(str(v.get("id")))
        try:
            nuevo = max(0.0, min(100.0, float(v.get("importance_score"))))
        except (TypeError, ValueError):
            continue
        if it is None:
            continue
        viejo = float(it.importance_score or 0)
        if nuevo - viejo < ZONA_SUBIDA_MIN:
            continue
        it.importance_score = nuevo
        it.reasoning = f"[Revisión editorial: {viejo:.0f} → {nuevo:.0f}] {str(v.get('reasoning') or '').strip()}".strip()
        meta = it.item.metadata if isinstance(it.item.metadata, dict) else {}
        it.item.metadata = meta
        meta["zona_gris"] = {"puntaje_previo": viejo}
        logger.info(f"ZONA GRIS: \"{it.item.title}\" {viejo:.0f} -> {nuevo:.0f}")
        subidas += 1
    # 14 dic: también lo que se revisó y no subió, para saber por qué quedó abajo.
    sin_subir = [it for it in candidatas if not (isinstance(it.item.metadata, dict) and it.item.metadata.get("zona_gris"))]
    logger.info("ZONA GRIS: %d revisadas, %d subidas; sin subir: %s", len(candidatas), subidas,
                "; ".join(f"{(it.item.title or '')[:70]} ({float(it.importance_score or 0):.0f}"
                          f"{', vigencia' if con_vigencia(it) else ''})" for it in sin_subir) or "ninguna")
    return subidas


async def revisar_zona_gris(items: List[Any], client, deep_profile: int, excluir=None) -> int:
    """Sube en sitio el puntaje de las notas de la franja media que lo merecen."""
    if os.getenv("ZONA_GRIS", "1").lower() in {"0", "false", "no"} or not client:
        return 0
    candidatas = candidatas_zona_gris(items, excluir)
    if not candidatas:
        return 0
    datos = [{
        "id": it.item.id, "medio": _fuente(it), "puntaje": it.importance_score,
        "titulo": (it.item.title or "")[:200],
        "resumen": (it.summary or "")[:500],
        "texto": " ".join((it.item.content or "").split())[:600],
        "razon_del_filtro": (it.reasoning or "")[:250],
    } for it in candidatas]
    veredictos = await _llamar(client, ZONA_GRIS, json.dumps(datos, ensure_ascii=False), deep_profile,
                               "zona_gris.rescore", "Revisa las notas de la lista según tus instrucciones.")
    return aplicar_zona_gris(candidatas, veredictos or {})


def resumen_solo_titular(category_reports: Dict[str, Any]) -> int:
    """23 dic: de una entrada de regulador que solo trae el título, el modelo escribió que
    el Banco Central de Chile «publicó un proyecto de ley» (era una presentación sobre
    uno en trámite). Sin texto, el resumen lo arma el código y no afirma nada más."""
    n = 0
    for rep in (category_reports or {}).values():
        vistos = set()
        for a in list(getattr(rep, "all_items", None) or []) + list(getattr(rep, "top_items", None) or []):
            it = a.item
            if id(a) in vistos or getattr(it, "source_type", "") != "regulator":
                continue
            vistos.add(id(a))
            if len(" ".join((it.content or "").split())) > len(it.title or "") + 80:
                continue
            meta = it.metadata if isinstance(it.metadata, dict) else {}
            quien = meta.get("regulator") or it.source or "el regulador"
            titulo = (getattr(a, "titulo", "") or it.title or "").strip().rstrip(".")
            a.summary = f"Publicación de {quien}: «{titulo}»."
            n += 1
    return n

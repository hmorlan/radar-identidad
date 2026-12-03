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
    candidatos = grupos_candidatos(elegibles, grupos)
    if not candidatos:
        return []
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
    return aplicar(candidatos, veredictos or {})

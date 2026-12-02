"""Seguimientos que la continuidad por LLM no ve: el mismo hecho con otro nombre.

2 dic: el titular del 25 nov ("brecha de IDScan") volvió el 2 dic como "caso Nexus"
sin marca de seguimiento. Aquí se compara, sin IA, cada candidato contra las notas
de las últimas ediciones por nombres propios poco comunes y cifras en común. El
resultado es una pista ("posible_seguimiento") para el redactor y la verificación,
no una marca automática.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Set

# Nombres que aparecen en demasiadas historias para servir de huella.
_COMUNES = set("""
google microsoft meta apple amazon openai anthropic github fbi cisa nist ietf openid fido
eeuu ee uu usa eu ue ia ai api apis llm llms mfa sso oauth jwt passkey passkeys
the this that these with from para como segun según seguimiento que qué los las el la un una
en por con del sus pero tras sobre entre desde hasta cuando donde reuters bloomberg
agent agents agente agentes group working security seguridad digital identidad identity web
foundation update biometric system sistema network networks unit reino unido united kingdom
states estados unidos nacional national comision comisión oficina banco bank gobierno
government ministerio ministry brecha breach data datos cyber ciberataque attack auth
authorization autorizacion autorización pdf esa este esta estos estas otro otra
""".split())
# Nombres compuestos juntos ("Hugging Face", "College Board"): cuentan como uno.
_NOMBRE = re.compile(r"\b[A-ZÁÉÍÓÚÑ][A-Za-z0-9ÁÉÍÓÚÑáéíóúñ\-]{1,}(?:\.[a-z]{2,4})?"
                     r"(?:[ ]+[A-ZÁÉÍÓÚÑ][A-Za-z0-9ÁÉÍÓÚÑáéíóúñ\-]{1,})*")
# Cifras de 3 dígitos o más (o con decimales/miles), sin años ni ceros sueltos.
_CIFRA = re.compile(r"\b\d{3,}(?:[.,]\d+)*\b|\b\d{1,2}[.,]\d+\b")


def _plano(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def huellas(texto: str) -> Dict[str, Set[str]]:
    """Nombres propios poco comunes y cifras (sin años) de un texto."""
    nombres = set()
    for m in _NOMBRE.findall(texto or ""):
        partes = [p for p in _plano(re.sub(r"\.[a-z]{2,4}$", "", m)).split() if p not in _COMUNES]
        k = " ".join(partes)
        if len(k) >= 3:
            nombres.add(k)
    cifras = {c.replace(",", ".") for c in _CIFRA.findall(texto or "")
              if not re.fullmatch(r"(19|20)\d\d", c) and re.search(r"[1-9]", c)}
    return {"nombres": nombres, "cifras": cifras}


def previous_notes(web_dir: str, target_date: str, editions: int = 3, window_days: int = 10) -> List[Dict[str, Any]]:
    data = os.path.join(web_dir or "", "data")
    try:
        target = datetime.strptime(target_date, "%Y-%m-%d")
        fechas = sorted(d for d in os.listdir(data)
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and d < target_date
                        and (target - datetime.strptime(d, "%Y-%m-%d")).days <= window_days)
    except (OSError, ValueError):
        return []
    notas = []
    for fecha in fechas[-editions:]:
        try:
            with open(os.path.join(data, fecha, "summary.json"), encoding="utf-8") as f:
                edition = json.load(f).get("edition") or {}
        except (OSError, ValueError):
            continue
        for n in edition.get("notas") or []:
            texto = " ".join(str(n.get(k) or "") for k in ("title", "titulo", "que_paso"))
            notas.append({"fecha": fecha, "item_id": n.get("item_id"), "categoria": n.get("category"),
                          "titulo": n.get("title") or n.get("titulo"), "url": n.get("url"),
                          "huellas": huellas(texto)})
    return notas


def frecuencias(textos: Iterable[str]) -> Dict[str, int]:
    """En cuántos textos del día aparece cada nombre: los muy repetidos no distinguen."""
    df: Dict[str, int] = {}
    for t in textos:
        for k in huellas(t)["nombres"]:
            df[k] = df.get(k, 0) + 1
    return df


def posible_seguimiento(texto: str, url: str, notas: Iterable[Dict[str, Any]],
                        df: Optional[Dict[str, int]] = None, max_df: int = 4) -> Optional[Dict[str, Any]]:
    """La nota anterior más parecida: misma URL, o 2 nombres poco frecuentes en común,
    o 1 nombre poco frecuente y 1 cifra."""
    h = huellas(texto)
    raros = {k for k in h["nombres"] if (df or {}).get(k, 1) <= max_df}
    mejor = None
    for n in notas:
        if url and n.get("url") and url.rstrip("/") == str(n["url"]).rstrip("/"):
            return {"fecha": n["fecha"], "item_id": n["item_id"], "titulo": n["titulo"], "motivo": "misma URL"}
        nombres = raros & n["huellas"]["nombres"]
        cifras = h["cifras"] & n["huellas"]["cifras"]
        if len(nombres) >= 2 or (nombres and cifras):
            puntos = 2 * len(nombres) + len(cifras)
            if not mejor or puntos > mejor[0]:
                mejor = (puntos, {"fecha": n["fecha"], "item_id": n["item_id"], "titulo": n["titulo"],
                                  "motivo": "en común: " + ", ".join(sorted(nombres) + sorted(cifras))})
    return mejor[1] if mejor else None

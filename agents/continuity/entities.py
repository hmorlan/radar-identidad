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
    cves = {c.upper() for c in _CVE.findall(texto or "")}
    # Los números de un CVE no cuentan como cifras sueltas.
    cifras = {c for c in cifras if not any(c in cve for cve in cves)}
    return {"nombres": nombres, "cifras": cifras, "cves": cves}


_CVE = re.compile(r"\bCVE-\d{4}-\d{4,}\b", re.I)
_ENLACE = re.compile(r"#item-([0-9a-fA-F]+)")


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


def distintivos(titulo: str) -> Set[str]:
    """Nombres de un título que identifican una historia: con cifra, mayúscula interna o
    guion (AU10TIX, HashiCorp, Shai-Hulud, NHN PAYCO) o de dos palabras o más (EVE
    Online, Sri Lanka). Una palabra sola (Texas, Ofcom, Deloitte) o una sigla corta
    (FTC, EFF) sale en demasiadas historias distintas."""
    out = set()
    # 21 dic: marcas que empiezan con cifra (1Password) no las ve _NOMBRE.
    for m in re.findall(r"\b\d+[A-ZÁÉÍÓÚÑ][A-Za-z0-9]{2,}\b", titulo or ""):
        out.add(_plano(m))
    for m in _NOMBRE.findall(titulo or ""):
        raw = re.sub(r"\.[a-z]{2,4}$", "", m).strip()
        palabras = raw.split()
        sigla_corta = len(palabras) == 1 and raw.isupper() and len(raw) <= 4
        marca = bool(re.search(r"\d|-|[a-záéíóúñ][A-ZÁÉÍÓÚÑ]", raw)) or (raw.isupper() and len(raw) >= 5)
        if sigla_corta or not (marca or len(palabras) >= 2):
            continue
        k = " ".join(p for p in _plano(raw).split() if p not in _COMUNES)
        if " " not in k:
            # 18 dic: «OpenID Connect» quedaba en «connect». Si queda una palabra, debe
            # ser distintiva por sí misma (cifra, guion, mayúscula interna o sigla larga).
            sola = next((w for w in palabras if _plano(w) == k), "")
            if not (re.search(r"\d|-|[a-záéíóúñ][A-ZÁÉÍÓÚÑ]", sola) or (sola.isupper() and len(sola) >= 5)):
                continue
        if len(k) >= 3:
            out.add(k)
    return out


def _bigramas(nombre: str) -> Set[str]:
    """Pares de palabras seguidas: «texas international bancshares» y «international
    bancshares corporation» comparten «international bancshares»."""
    p = nombre.split()
    return {f"{a} {b}" for a, b in zip(p, p[1:])}


def _ediciones(web_dir: str, target_date: str, editions: int, window_days: int) -> List[str]:
    data = os.path.join(web_dir or "", "data")
    try:
        target = datetime.strptime(target_date, "%Y-%m-%d")
        fechas = sorted(d for d in os.listdir(data)
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and d < target_date
                        and (target - datetime.strptime(d, "%Y-%m-%d")).days <= window_days)
    except (OSError, ValueError):
        return []
    return fechas[-editions:]


def _textos(node: Any) -> Iterable[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            if not k.endswith("_html"):
                yield from _textos(v)
    elif isinstance(node, list):
        for v in node:
            yield from _textos(v)


def previous_entries(web_dir: str, target_date: str, editions: int = 3,
                     window_days: int = 10) -> List[Dict[str, Any]]:
    """18 dic (paso 5e): las entradas que el lector vio en las últimas ediciones, no solo
    las notas: las enlazadas desde el resumen ejecutivo, los resúmenes de categoría y los
    temas. El 14 y el 16 dic F5, International Bancshares, AU10TIX y PAYCO volvieron sin
    marca porque solo habían salido en el resumen. Los nombres salen del título."""
    data = os.path.join(web_dir or "", "data")
    out: List[Dict[str, Any]] = []
    for fecha in _ediciones(web_dir, target_date, editions, window_days):
        day = os.path.join(data, fecha)
        try:
            with open(os.path.join(day, "summary.json"), encoding="utf-8") as f:
                summary = json.load(f)
        except (OSError, ValueError):
            continue
        visibles = {str(n.get("item_id")) for n in (summary.get("edition") or {}).get("notas") or []}
        for t in _textos({k: v for k, v in summary.items() if k not in ("edition", "reparaciones")}):
            visibles.update(m.lower() for m in _ENLACE.findall(t))
        for cat in ("news", "research", "social", "reddit"):
            try:
                with open(os.path.join(day, f"{cat}.json"), encoding="utf-8") as f:
                    items = json.load(f).get("items") or []
            except (OSError, ValueError):
                continue
            for it in items:
                # Todas las entradas publicadas cuentan por URL o CVE (F5, 14 dic: estaba
                # en la lista en la posición 52); por nombre, solo las que salieron en el
                # resumen o los temas (con todas, «Mercado Libre» o «EUDI Wallet» unían
                # historias distintas).
                visible = str(it.get("id", "")).lower() in visibles
                h = huellas(str(it.get("title") or ""))
                h["cves"] |= huellas(str(it.get("summary") or ""))["cves"]
                h["distintivos"] = distintivos(str(it.get("title") or ""))
                if not visible:
                    h["distintivos"] = set()
                out.append({"fecha": fecha, "item_id": it.get("id"), "categoria": cat,
                            "titulo": it.get("title"), "url": it.get("url"), "huellas": h,
                            "tipo": "entrada", "visible": visible})
    return out


def previous_notes_older(web_dir: str, target_date: str, days: int = 30, skip: int = 3) -> List[Dict[str, Any]]:
    """21 dic: las notas de los últimos 30 días que quedan fuera de las 3 ediciones
    anteriores (1Password fue nota el 27 nov y volvió el 21 dic sin marca). Solo cuentan
    por nombre distintivo en el título, como las entradas visibles."""
    fechas = _ediciones(web_dir, target_date, 999, days)
    fechas = fechas[:-skip] if skip else fechas
    out: List[Dict[str, Any]] = []
    for fecha in fechas:
        try:
            with open(os.path.join(web_dir, "data", fecha, "summary.json"), encoding="utf-8") as f:
                notas = (json.load(f).get("edition") or {}).get("notas") or []
        except (OSError, ValueError):
            continue
        for n in notas:
            titulo = str(n.get("title") or "")
            h = huellas(titulo)
            h["cves"] |= huellas(str(n.get("que_paso") or ""))["cves"]
            h["distintivos"] = distintivos(titulo)
            out.append({"fecha": fecha, "item_id": n.get("item_id"), "categoria": n.get("category"),
                        "titulo": titulo, "url": n.get("url"), "huellas": h, "tipo": "entrada", "visible": True})
    return out


def frecuencias(textos: Iterable[str]) -> Dict[str, int]:
    """En cuántos textos del día aparece cada nombre: los muy repetidos no distinguen."""
    df: Dict[str, int] = {}
    for t in textos:
        for k in huellas(t)["nombres"]:
            df[k] = df.get(k, 0) + 1
    return df


def posible_seguimiento(texto: str, url: str, notas: Iterable[Dict[str, Any]],
                        df: Optional[Dict[str, int]] = None, max_df: int = 4,
                        titulo: str = "") -> Optional[Dict[str, Any]]:
    """La nota o entrada anterior más parecida: misma URL, mismo CVE, 2 nombres poco
    frecuentes en común, 1 nombre poco frecuente y 1 cifra, o (18 dic, entradas) un
    nombre muy poco frecuente que está en los dos títulos."""
    h = huellas(texto)
    raros = {k for k in h["nombres"] if (df or {}).get(k, 1) <= max_df}
    # Título y arranque del texto (16 dic: el título en español de International
    # Bancshares no traía el nombre; la entrada sí, en la primera frase).
    en_titulo = (distintivos(titulo) | distintivos(texto[:600])) if titulo else set()
    mejor = None
    for n in notas:
        if url and n.get("url") and url.rstrip("/") == str(n["url"]).rstrip("/"):
            return {"fecha": n["fecha"], "item_id": n["item_id"], "titulo": n["titulo"], "motivo": "misma URL"}
        cves = h["cves"] & n["huellas"].get("cves", set())
        if cves:
            return {"fecha": n["fecha"], "item_id": n["item_id"], "titulo": n["titulo"],
                    "motivo": "mismo CVE: " + ", ".join(sorted(cves))}
        nombres = raros & n["huellas"]["nombres"]
        cifras = h["cifras"] & n["huellas"]["cifras"]
        if n.get("tipo") == "entrada":
            comunes = {a for a in en_titulo for b in n["huellas"].get("distintivos", set())
                       if a == b or _bigramas(a) & _bigramas(b)}
            if comunes:
                puntos = 1 + len(comunes)
                if not mejor or puntos > mejor[0]:
                    mejor = (puntos, {"fecha": n["fecha"], "item_id": n["item_id"], "titulo": n["titulo"],
                                      "motivo": "en los dos títulos: " + ", ".join(sorted(comunes))})
            continue
        if len(nombres) >= 2 or (nombres and cifras):
            puntos = 2 * len(nombres) + len(cifras)
            if not mejor or puntos > mejor[0]:
                mejor = (puntos, {"fecha": n["fecha"], "item_id": n["item_id"], "titulo": n["titulo"],
                                  "motivo": "en común: " + ", ".join(sorted(nombres) + sorted(cifras))})
    return mejor[1] if mejor else None


_GENERICAS = set("""critical critica vulnerabilidad vulnerability falla fallo flaw ataque attacks hackers
nueva nuevo evasion toma control cuentas account accounts alerta aviso informe report
""".split())


def _palabras(texto: str) -> Set[str]:
    return {p for k in huellas(texto)["nombres"] for p in k.split()
            if len(p) >= 4 and p not in _COMUNES and p not in _GENERICAS}


def nota_mas_reciente(titulo: str, titulo_original: str, fecha_original: str,
                      notas: Iterable[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Para un seguimiento YA confirmado: la nota posterior a la original sobre lo mismo.

    23 dic: Keycloak se marcó «del 18 de diciembre» (una entrada de Redes) cuando había
    sido nota el 21. Exige un nombre propio en los tres títulos."""
    comunes = _palabras(titulo) & _palabras(titulo_original)
    mejor = None
    for n in notas:
        if n.get("tipo") == "entrada" or str(n.get("fecha") or "") <= str(fecha_original or ""):
            continue
        if comunes & _palabras(str(n.get("titulo") or "")) and (not mejor or n["fecha"] > mejor["fecha"]):
            mejor = n
    return mejor

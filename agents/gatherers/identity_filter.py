"""Filtro previo de identidad para fuentes ruidosas (directiva ``filtro=identidad``).

Algunas fuentes publican mucho y casi nada de identidad: boletines de
vulnerabilidades (CERT-FR), secciones generalistas de tecnología o finanzas. Para
no gastar triage en ellas, sus entradas solo pasan si el título o el resumen
mencionan algo de identidad, credenciales, fraude o agentes. Está pensado para no
perder notas (prefiere dejar pasar de más): el triage con Haiku decide después.

Cubre español, inglés y francés.
"""
from __future__ import annotations

import re

_TERMS = [
    # Identidad y autenticación. En español, "identidad", "sesión" y "verificación"
    # solas son ambiguas en notas de política o finanzas; por eso van con contexto.
    r"identity", r"identities", r"identité", r"identidad digital", r"robo de identidad",
    r"usurpaci[oó]n de identidad", r"suplantaci[oó]n de identidad", r"identidad (?:electr|biom|oficial)",
    r"identificaci[oó]n (?:digital|oficial|biom|electr)", r"identifiant",
    r"authent", r"autentic", r"authentif",
    r"credential", r"credencial", r"password", r"contraseñ", r"mot de passe",
    r"passkey", r"\bmfa\b", r"\b2fa\b", r"multi-?fact", r"multifactor", r"doble factor",
    r"\boauth", r"openid", r"\bsso\b", r"single sign", r"inicio de sesi[oó]n", r"\blog-?in\b",
    r"session hijack", r"session token", r"secuestro de sesi", r"cookies? de sesi", r"cookies? de session",
    r"\btokens?\b", r"jeton", r"active directory", r"kerberos",
    r"privileged access", r"privilege escalation", r"escalada de privilegios",
    r"acceso privilegiado", r"élévation de privil", r"control de acceso", r"access control", r"contr[oô]le d.acc[eè]s",
    r"acceso no autorizado", r"unauthori[sz]ed access", r"acc[eè]s non autoris", r"account takeover",
    r"toma de cuentas?", r"robo de cuentas?", r"cuentas? (?:hackead|robad|comprometid)",
    # Suplantación y fraude
    r"phishing", r"smishing", r"vishing", r"hame[cç]onnage", r"suplant", r"usurpa", r"impersonat",
    r"spoof", r"deepfake", r"ultrafalso", r"voz clonada", r"clonaci[oó]n de voz", r"voice clon",
    r"fraud", r"estafa", r"arnaque", r"\bscams?\b", r"robo de datos", r"filtraci[oó]n de datos",
    r"data breach", r"\bbreach", r"fuite de donn", r"brecha de (?:datos|seguridad)",
    r"(?:datos|información) (?:filtrad|expuest|robad)", r"se filtraron", r"ciberataque", r"hackeo",
    # Verificación, regulación e identidad digital
    r"verifiable credential", r"credenciales? verificables?", r"decentrali[sz]ed identi",
    r"identificador(?:es)? descentralizado", r"\bkyc\b", r"biometr", r"reconocimiento facial", r"facial recogn", r"reconnaissance faciale",
    r"verificaci[oó]n de (?:identidad|edad)", r"identity verification", r"age verification", r"age (?:checks?|assurance)", r"comprobaci[oó]n de edad", r"online safety act",
    r"v[ée]rification d.(?:identit|[aâ]ge)", r"eidas", r"\beudi\b", r"digital id\b", r"\bid digital", r"digital driver.?s licen[cs]e",
    r"licencia (?:de conducir )?digital", r"digital wallet", r"identity wallet",
    r"cartera digital", r"\bcurp\b", r"firma electr", r"signature [ée]lectronique",
    r"protecci[oó]n de datos", r"datos personales", r"privacy", r"\bgdpr\b", r"\brgpd\b",
    # Agentes de IA que actúan en nuestro nombre
    r"agentes? de (?:ia|inteligencia artificial)", r"\bagentes?\b.{0,60}\b(?:ia|inteligencia artificial)\b", r"\bai agents?\b", r"\bagentic", r"\bmcp\b",
    r"agent d.ia", r"agents? ia\b", r"agent name service", r"agent identity", r"identidad de (?:los )?agentes",
    # 3 dic (segunda ronda): temas que casi no se recolectaban.
    # Identidades no humanas y secretos
    r"non-human identit", r"machine identit", r"identidad(?:es)? no humanas?", r"workload identit",
    r"\bapi keys?\b", r"claves? (?:de )?api\b", r"service accounts?", r"cuentas? de servicio",
    r"secrets? (?:leak|sprawl|expos)", r"secretos? (?:filtrad|expuest)",
    # Acceso delegado a cuentas financieras y venta de datos
    r"open banking", r"open finance", r"finanzas abiertas", r"banca abierta",
    r"data brokers?", r"venta de datos", r"br[oó]kers? de datos",
    # Correo, llamadas y línea telefónica como prueba de identidad
    r"\bdmarc\b", r"\bbimi\b", r"\bdkim\b", r"business email compromise", r"compromiso de correo",
    r"caller id", r"call masking", r"stir/shaken", r"identificador de llamadas",
    r"sim.?swap", r"duplicado de (?:la )?sim", r"intercambio de sim", r"robo de l[ií]nea",
    r"padr[oó]n (?:nacional )?de (?:usuarios|l[ií]neas|telefon)", r"registro de l[ií]neas",
    # Identidades falsas en el trabajo
    r"fake (?:it |remote )?workers?", r"north korean (?:it |remote )?workers?",
    r"trabajadores? (?:de ti |remotos? )?(?:falsos?|norcoreanos?)", r"synthetic identit", r"identidad(?:es)? sint[eé]ticas?",
    # Identificación de gobierno y prueba de humanidad
    r"llave ?mx", r"c[eé]dula (?:digital|de identidad)", r"\bdni (?:digital|electr)", r"\breniec\b", r"\brenaper\b",
    r"registradur[ií]a", r"documento nacional de identidad", r"mobile driver", r"\bmdl\b",
    r"world ?id\b", r"proof of (?:personhood|humanity)", r"prueba de humanidad", r"iris scan", r"escaneo de iris",
    # Sesiones ligadas al dispositivo y robo de sesiones
    r"device.bound", r"\bdbsc\b", r"\bdpop\b", r"attestation", r"play integrity", r"robo de sesi", r"session (?:theft|cookie)",
    r"infostealer",
    # 7 dic: identidad y ubicación del hardware de IA (Fleet Intelligence, control de exportación).
    r"fleet intelligence", r"(?:gpu|chip)s? (?:identity|location|verification|tracking|checks?)",
    r"verif\w* (?:the )?(?:gpu|chip)s?", r"chip (?:smuggling|diversion)", r"contrabando de chips",
    # Procedencia de contenido y agentes manipulados
    r"\bc2pa\b", r"content credentials", r"content provenance", r"procedencia de(?:l)? contenido", r"marcas? de agua",
    r"watermark", r"synthid", r"prompt injection", r"inyecci[oó]n de (?:prompts?|instrucciones)",
    # 3 dic: la criptografía que firma y autentica (migración poscuántica, certificados web).
    r"post-?quantum", r"pos-?cu[aá]ntic", r"post-?cu[aá]ntic", r"\bpqc\b", r"ml-dsa", r"ml-kem",
    r"quantum-(?:safe|resistant)", r"criptoan[aá]lisis", r"cryptanaly", r"cryptographic (?:break|attack)",
    r"certificate authorit", r"\bdistrust", r"root certificate", r"\bca certificates?", r"certificados? ra[ií]z", r"autoridad(?:es)? de certificaci[oó]n", r"root (?:store|program)",
    r"cryptograph(?:y|ers?|ic) (?:break|incident|review|crisis)", r"break(?:ing|s)? (?:the )?encryption",
    r"encryption (?:break|crisis|discover)", r"quantum.{0,40}(?:encrypt|cifrad)", r"(?:encrypt|cifrad).{0,40}cu[aá]ntic",
    r"\blattice", r"ret[ií]culos?",
    r"\bca/b(?:rowser)? forum", r"\bcabforum", r"certificados? (?:digital|ssl|tls)", r"tls certificate",
]
_RE = re.compile("|".join(_TERMS), re.IGNORECASE)

FILTERS = {"identidad", "titulo"}


def matches(text: str) -> bool:
    """True si el texto toca algo de identidad (criterio amplio)."""
    return bool(text) and bool(_RE.search(text))


def matches_feed_entry(filtro: str, title: str, content: str = "") -> bool:
    """Aplica la directiva de un feed.

    - ``identidad``: título y resumen (primeros 1500 caracteres).
    - ``titulo``: solo el título. Para boletines como los de CERT-FR, cuya
      descripción siempre lista impactos genéricos ("usurpation", "élévation de
      privilèges") aunque el aviso no tenga nada de identidad.
    """
    if filtro == "titulo":
        return matches(title)
    return matches(f"{title} {(content or '')[:1500]}")


# Contenido patrocinado que algunos medios (The Hacker News, SC Media) publican en su
# feed de noticias: webinars, "expert insights" y notas pagadas. No es cobertura.
_SPONSORED_RE = re.compile(
    r"^\s*(?:\[?(?:webinar|sponsored|patrocinado|expert insights?|partner content)\]?\s*[:|\-–]|"
    r"\[?(?:webinar|sponsored)\])",
    re.IGNORECASE,
)


_SPONSORED_AUTHOR_RE = re.compile(r"^\s*(?:sponsored by|presented by|patrocinado por|en colaboraci[oó]n con)\b", re.I)
# 30 nov: tribuna en Biometric Update firmada "By Kateryna Halkina, Senior Business
# Development Manager": la firma no trae el nombre de la empresa, pero el cargo comercial
# delata una tribuna de proveedor (política B).
_VENDOR_BYLINE_RE = re.compile(
    r"^\s*(?:guest post\s+)?by\s+[^,\n]{3,60},\s*(?:the\s+)?(?:senior\s+|global\s+|head of\s+)?"
    r"(?:business development|sales|marketing|product marketing|partnerships|"
    r"chief [a-z ]{2,30} officer|ceo|cto|coo|cmo|founder|co-?founder|vice president|vp)\b",
    re.I,
)


_IETF_ADMIN_RE = re.compile(
    r"request for posting confirmation|posting confirmation emailed|"
    r"submission of .* awaits|\bmanual post requested\b",
    re.I,
)


def is_ietf_admin_notice(title: str, content: str) -> bool:
    """Avisos administrativos del datatracker del IETF que no dicen nada del borrador."""
    return bool(_IETF_ADMIN_RE.search(f"{title or ''} {(content or '')[:300]}"))


# 2 dic: anuncios de webinars de ID-Pal y Shufti en Biometric Update sin "Webinar:" en
# el título; se reconocen por el cuerpo.
_WEBINAR_BODY_RE = re.compile(
    r"\b(?:join|register|regístrate|inscríbete)\b[^.]{0,120}\b(?:webinar|panel discussion|"
    r"live session|seminario web|sesión en vivo)\b|\b(?:webinar|seminario web)\b[^.]{0,80}\b(?:register|registro|on demand)\b",
    re.I)


def is_sponsored(title: str, author: str = "", content: str = "") -> bool:
    """Webinars, contenido patrocinado y tribunas firmadas por un cargo comercial."""
    if _SPONSORED_RE.search(title or ""):
        return True
    if _WEBINAR_BODY_RE.search((content or "")[:600]):
        return True
    if _SPONSORED_AUTHOR_RE.search(author or ""):
        return True
    return bool(_VENDOR_BYLINE_RE.search((content or "")[:300]))


# 27 nov (política B de proveedores, config/proveedores.txt): fuera de las listas lo
# que publica un proveedor de identidad, fraude o verificación (por dominio) y las
# tribunas que firma la empresa (autor = nombre del proveedor).
_PROVEEDORES = None


def _load_proveedores():
    global _PROVEEDORES
    if _PROVEEDORES is not None:
        return _PROVEEDORES
    import os
    from pathlib import Path
    path = Path(os.getenv("PROVEEDORES_CONFIG") or Path(__file__).resolve().parents[2] / "config" / "proveedores.txt")
    dominios, nombres, seccion = set(), set(), ""
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            if line.startswith("[") and line.endswith("]"):
                seccion = line[1:-1].strip().lower()
                continue
            if seccion not in ("identidad", "excluidos") or "|" not in line:
                continue
            dom, names = (x.strip() for x in line.split("|", 1))
            dominios.add(dom.lower().removeprefix("www."))
            nombres.update(n.strip().lower() for n in names.split(",") if n.strip())
    except OSError:
        pass
    _PROVEEDORES = (dominios, nombres)
    return _PROVEEDORES


def is_identity_vendor(url: str = "", author: str = "") -> bool:
    """True si el enlace es de un proveedor de identidad/fraude/verificación o si la
    entrada la firma uno de ellos."""
    from urllib.parse import urlparse
    dominios, nombres = _load_proveedores()
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower().removeprefix("www.")
    ruta = f"{host}{parsed.path or ''}".lower()
    # 3 dic: una entrada con ruta (dominio/ruta) excluye solo esa sección del sitio,
    # p. ej. el blog de identidad de Palo Alto sin tocar a Unit 42.
    if host and any(ruta.startswith(d) if "/" in d else (host == d or host.endswith("." + d))
                    for d in dominios):
        return True
    a = (author or "").strip().lower()
    return bool(a) and a in nombres

"""Nombres de fuente legibles para el sitio.

Muchos feeds traen títulos de canal como "Security News | TechCrunch",
"www.theregister.com - Articles" o "I-D list for Web Authorization Protocol RSS
Feed" (revisión de Hiram, 20 nov). Aquí se limpian para mostrarlos.
"""
from __future__ import annotations

import re

EXACT = {
    "stories by juan pablo castro on medium": "Juan Pablo Castro (Cybersecurity Compass)",
    "security news | techcrunch": "TechCrunch",
    "www.theregister.com - articles": "The Register",
    "darkreading": "Dark Reading",
    "ai | the verge": "The Verge",
    "security latest": "WIRED",
    "es.wired.com": "WIRED en Español",
    "infosecurity-magazine.com": "Infosecurity Magazine",
    "scm feed for latest": "SC Media",
    "all cisa advisories": "CISA",
    "el tiempo.com -tecnología": "El Tiempo",
    "la nacion - tecnología": "La Nación",
    "portafolio.co -tecnología": "Portafolio",
    "eldiario.es - tecnología": "elDiario.es",
    "expansión - tecnología": "Expansión",
    "linux foundation - press releases": "Linux Foundation",
    "the record from recorded future news": "The Record",
    "payments dive - latest news": "Payments Dive",
    "arxiv (cryptography and security)": "arXiv (criptografía y seguridad)",
}
# Dominios de artículos que llegan desde redes (Bluesky, Hacker News): la nota
# enlaza al original y muestra el nombre del medio, no el dominio.
HOSTS = {
    "theregister.com": "The Register", "ncsc.gov.uk": "NCSC (Reino Unido)",
    "mezha.net": "Mezha", "elporvenir.mx": "El Porvenir", "abc.es": "ABC",
    "cointelegraph.com": "Cointelegraph", "unite.ai": "Unite.AI",
    "sphericalcowconsulting.com": "Heather Flanagan (Spherical Cow)", "techcrunch.com": "TechCrunch",
    "bleepingcomputer.com": "BleepingComputer", "thehackernews.com": "The Hacker News",
    "darkreading.com": "Dark Reading", "wired.com": "WIRED", "es.wired.com": "WIRED en Español",
    "therecord.media": "The Record", "krebsonsecurity.com": "Krebs on Security",
    "arstechnica.com": "Ars Technica", "theverge.com": "The Verge", "404media.co": "404 Media",
    "csoonline.com": "CSO Online", "securityweek.com": "SecurityWeek",
    "biometricupdate.com": "Biometric Update", "helpnetsecurity.com": "Help Net Security",
    # 11 dic: nombres crudos que marcó el lint.
    "safedep.io": "SafeDep", "vanguardia.com.mx": "Vanguardia", "ofcom.org.uk": "Ofcom",
    "jetstream.blog": "Jetstream",
    "infosecurity-magazine.com": "Infosecurity Magazine", "reuters.com": "Reuters",
    "bloomberg.com": "Bloomberg", "nytimes.com": "The New York Times",
    "washingtonpost.com": "The Washington Post", "theguardian.com": "The Guardian",
    "ft.com": "Financial Times", "wsj.com": "The Wall Street Journal", "bbc.com": "BBC",
    "elpais.com": "El País", "elfinanciero.com.mx": "El Financiero",
    "eleconomista.com.mx": "El Economista", "expansion.mx": "Expansión", "milenio.com": "Milenio",
    "eff.org": "EFF", "derechosdigitales.org": "Derechos Digitales", "r3d.mx": "R3D",
    "arxiv.org": "arXiv", "github.com": "GitHub", "datatracker.ietf.org": "IETF",
    # 25 nov: nombres que llegaban crudos (dominio o título genérico del feed)
    "correctiv.org": "CORRECTIV", "lemonde.fr": "Le Monde", "teletica.com": "Teletica",
    "gestion.pe": "Diario Gestión", "df.cl": "Diario Financiero", "pymnts.com": "PYMNTS",
    "americanbanker.com": "American Banker", "cyberscoop.com": "CyberScoop",
    "cybersecuritydive.com": "Cybersecurity Dive", "scworld.com": "SC Media",
    "idtechwire.com": "ID Tech", "dplnews.com": "DPL News", "lanacion.com.ar": "La Nación",
    "eltiempo.com": "El Tiempo", "portafolio.co": "Portafolio", "eldiario.es": "elDiario.es",
    "elnacional.com.do": "El Nacional", "elnuevodiario.com.do": "El Nuevo Diario",
    "openid.net": "OpenID Foundation", "modelcontextprotocol.io": "Model Context Protocol",
    "ciberseguridadlatam.com": "CiberSeguridad Latam", "nist.gov": "NIST", "fidoalliance.org": "FIDO Alliance",
    "meganoticias.mx": "Meganoticias", "elpinero.mx": "El Piñero", "adnsureste.info": "ADN Sureste",
    "e-tlaxcala.mx": "E-Tlaxcala", "24-horas.mx": "24 Horas",
}
_HOST_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")

_IETF = re.compile(r"^I-D list for (.+?)(?: RSS Feed)?$", re.I)
_IETF_GROUPS = {"web authorization protocol": "OAuth"}
_SUFFIX = re.compile(r"\s+[-–|]\s*(latest news|articles|all|feed|rss)$", re.I)


# Títulos de feed que no dicen qué medio es: se usa el dominio del enlace (25 nov:
# "Lo último" era El Economista; "All Feed", un feed de investigación).
GENERIC = {"lo último", "lo ultimo", "últimas noticias", "ultimas noticias", "noticias", "portada",
           "inicio", "home", "all feed", "all", "feed", "rss", "latest", "latest news", "news",
           "articles", "unknown", ""}
_PAGE_PREFIX = re.compile(r"^page\s+\d+\s*[-–|]\s*", re.I)


_MEDIUM = re.compile(r"^stories by (.+) on medium$", re.I)
_FEED_WORD = re.compile(r"\b(?:rss|feed)\b", re.I)


def display_source(name: str, url: str = "") -> str:
    """Nombre del medio para mostrar: limpia el título del feed y, si queda genérico o
    como un dominio pelón, lo saca del dominio del enlace."""
    from urllib.parse import urlparse

    cleaned = clean_source(_PAGE_PREFIX.sub("", (name or "").strip())).rstrip(" .,;:")
    host = (urlparse(url or "").hostname or "").lower().removeprefix("www.")
    if host == "oem.com.mx":  # 16 dic: Google News da «El Sol de México» para todo OEM
        cabecera = _oem(url)
        if cabecera:
            return cabecera
    # 18 dic: «Diario Financiero Online» (nombre del feed) frente a «Diario Financiero»
    # (cabecera de la página). Si el host está en HOSTS y el feed solo añade «Online»,
    # manda el nombre de la cabecera.
    if cleaned.lower().endswith(" online") and host:
        for h in (host, ".".join(host.split(".")[-2:])):
            if h in HOSTS and HOSTS[h].lower() == cleaned.lower()[:-7].strip():
                return HOSTS[h]
    m = _MEDIUM.match(cleaned)
    if m:  # "Stories by X on Medium": blog de autor, se cita por su nombre
        return f"{m.group(1).strip()} (Medium)"
    generic = (cleaned.lower() in GENERIC or bool(_HOST_RE.match(cleaned.lower().removeprefix("www.")))
               or ", " in cleaned  # "El Piñero, Periodismo y Debate": lema del feed
               or bool(_FEED_WORD.search(cleaned)))  # "SCM feed for Latest", "RSS de noticias de…"
    if generic and host:
        for h in (host, ".".join(host.split(".")[-2:]), ".".join(host.split(".")[-3:])):
            if h in HOSTS:
                return HOSTS[h]
        if cleaned.lower() in GENERIC or _FEED_WORD.search(cleaned):
            return host
    return cleaned


_OEM = {"elsoldemexico": "El Sol de México", "elsudcaliforniano": "El Sudcaliforniano",
        "laprensa": "La Prensa", "esto": "Esto", "elheraldodechihuahua": "El Heraldo de Chihuahua",
        "elheraldodetabasco": "El Heraldo de Tabasco", "eloccidental": "El Occidental",
        "diariodechihuahua": "Diario de Chihuahua", "noticiasdelsoldelalaguna": "Noticias de El Sol de la Laguna"}
_OEM_SOL = {"tlaxcala": "Tlaxcala", "puebla": "Puebla", "hidalgo": "Hidalgo", "toluca": "Toluca",
            "cuernavaca": "Cuernavaca", "tampico": "Tampico", "sanluis": "San Luis", "zacatecas": "Zacatecas",
            "durango": "Durango", "irapuato": "Irapuato", "leon": "León", "salamanca": "Salamanca",
            "sinaloa": "Sinaloa", "acapulco": "Acapulco", "orizaba": "Orizaba", "cordoba": "Córdoba",
            "tulancingo": "Tulancingo", "lalaguna": "La Laguna", "sanjuandelrio": "San Juan del Río",
            "queretaro": "Querétaro", "morelia": "Morelia", "parral": "Parral", "cuautla": "Cuautla",
            "mazatlan": "Mazatlán"}


def _oem(url: str) -> str:
    """Cabecera de OEM por la primera parte de la ruta (oem.com.mx/elsudcaliforniano/…)."""
    from urllib.parse import urlparse
    seg = (urlparse(url or "").path.strip("/").split("/") or [""])[0].lower()
    if seg in _OEM:
        return _OEM[seg]
    if seg.startswith("elsolde") and seg[7:] in _OEM_SOL:
        return f"El Sol de {_OEM_SOL[seg[7:]]}"
    return ""


def clean_source(name: str) -> str:
    raw = (name or "").strip()
    if not raw:
        return raw
    hit = EXACT.get(raw.lower())
    if hit:
        return hit
    host = raw.lower().removeprefix("www.")
    if _HOST_RE.match(host) and host in HOSTS:
        return HOSTS[host]
    m = _IETF.match(raw)
    if m:
        group = m.group(1).strip()
        return f"IETF ({_IETF_GROUPS.get(group.lower(), group)})"
    return _SUFFIX.sub("", raw).strip() or raw


# 27 nov: autores que no son personas ("Newsletter", "Redacción", el correo del feed
# de The Hacker News) y títulos con el medio pegado al final ("… - E-Tlaxcala",
# "… • OSD", "… (16:00 h)").
_AUTOR_GENERICO = {"unknown", "desconocido", "n/a", "newsletter", "admin", "staff", "editor",
                   "redacción", "redaccion", "editorial", "news desk"}
_EMAIL = re.compile(r"\S+@\S+\.\w+")
# 30 nov: "SC Staff", "ID Tech Editorial Team", "Redacción CSL", "(System)" y
# "Sponsored by Webz.io" no coincidían con la lista exacta. Compartido con el lint.
AUTOR_GENERICO_RE = re.compile(
    r"\b(?:staff|editorial team|editorial staff|redacci[oó]n|newsroom|news desk|"
    r"equipo editorial|sponsored by|patrocinado)\b|^\(?system\)?$|^admin$",
    re.I,
)


def clean_author(author, source: str = "") -> str:
    a = str(author or "").strip()
    if not a or a.lower() in _AUTOR_GENERICO or AUTOR_GENERICO_RE.search(a):
        return ""
    if _EMAIL.search(a) and not a.startswith("@"):  # @usuario@instancia es Mastodon, no correo
        return ""
    if source and a.lower() == source.strip().lower():
        return ""
    return a


_SUFIJO_HORA = re.compile(r"\s*\(\d{1,2}:\d{2}\s*h\)\s*$")
_SUFIJO_MEDIO = re.compile(r"\s+[-–|•]\s+([^-–|•]{2,32})$")


def _letters(x: str) -> str:
    return re.sub(r"[^a-z0-9]", "", x.lower())


def strip_title_suffix(title: str, source: str = "") -> str:
    t = _SUFIJO_HORA.sub("", title or "").strip()
    cut = max((t.rfind(sep), sep) for sep in (" - ", " – ", " | ", " • "))
    pos, sep = cut
    if pos > 0:
        tail = t[pos + len(sep):].strip()
        src = _letters(source or "")
        same = bool(src) and bool(_letters(tail)) and (_letters(tail) in src or src in _letters(tail))
        if 2 <= len(tail) <= 32 and (sep.strip() == "•" or same or tail.lower() in ("inicio", "home", "portada")):
            t = t[:pos].rstrip()
    return t

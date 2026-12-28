#!/usr/bin/env python3
"""
JSON Generator for SPA Frontend

Generates JSON data files from OrchestratorResult for the Svelte SPA to consume.
Outputs:
  - index.json: Date manifest with all available dates
  - {date}/summary.json: Executive summary and top items per category
  - {date}/{category}.json: Full items for each category
"""

import json
import os
import re
import logging
from datetime import datetime
from typing import Dict, Any, List, Optional
from pathlib import Path

import nh3

from generators.source_names import clean_author, clean_source, display_source, strip_title_suffix
from generators import social_filter
from generators.themes import merge_themes

logger = logging.getLogger(__name__)

# HTML sanitization allowlist for XSS prevention
ALLOWED_TAGS = {'a', 'strong', 'em', 'p', 'ul', 'li', 'h2', 'h3', 'h4', 'br', 'code'}
ALLOWED_ATTRIBUTES = {
    'a': {'href', 'class', 'target'},  # 'rel' handled by nh3's link_rel parameter
}

# URL scheme allowlist for published item links
_SAFE_URL_SCHEMES = ("http://", "https://", "mailto:")


# Bold, but only where the delimiters look deliberate.
#
# `\*\*(.+?)\*\*` treats any two asterisk pairs on a line as bold, so a
# significance marker like "(***)" in a stats writeup renders as "(<strong>*)".
# Requiring the run to be exactly two asterisks, and the content to start and
# end with a non-asterisk non-space, leaves such markers alone.
_BOLD_RE = re.compile(r'(?<!\*)\*\*(?!\s)([^*]|[^*].*?[^*\s])\*\*(?!\*)')

# Italic. Same deliberateness rule as bold, on a single asterisk: the marker
# must hug its content, and must not be part of a longer asterisk run (which is
# either bold or a footnote/significance marker).
_ITALIC_RE = re.compile(r'(?<![\*\w])\*(?!\s)([^*\n]*[^*\s])\*(?![\*\w])')

# Inline code. Source HTML carries <code> spans that the gatherers preserve as
# backticks; without this they render as literal backticks in prose.
_CODE_RE = re.compile(r'`([^`\n]+)`')


def _apply_bold(line: str) -> str:
    return _BOLD_RE.sub(r'<strong>\1</strong>', line)


def _apply_italic(line: str) -> str:
    return _ITALIC_RE.sub(r'<em>\1</em>', line)


def _apply_code(line: str) -> str:
    return _CODE_RE.sub(r'<code>\1</code>', line)


# 7 dic: el triage dejó en 9 resúmenes frases sobre su propio insumo («El texto
# disponible solo contiene el título.»), que el lector veía en Noticias.
_FRASE_INTERNA_RE = re.compile(
    r"\s*[^.!?]*\b(?:el texto disponible|solo contiene el t[ií]tulo|el texto recolectado|"
    r"no se dispone del texto|la entrada solo incluye|el contenido disponible solo contiene|"
    r"(?:el|la) (?:aviso|texto|contenido|extracto) recibid[oa]|el extracto (?:disponible|recibido)|"
    r"la fuente solo incluye el t[ií]tulo|aparece truncad[oa]|ninguna publicaci[oó]n trata directamente|"
    r"la informaci[oó]n proviene en su mayor[ií]a de titulares|por eso queda al final|m[aá]s divulgativa que informativa|solo hab[ií]a \**\d+\** candidatas|en lugar de 10\b|t[ií]tulo truncado en la fuente|"
    # 28 dic: comentarios del modelo sobre su insumo, publicados en tarjetas y resúmenes.
    r"el contenido disponible (?:es|son|solo)|solo tienen? el titular|la fuente no incluye el cuerpo|el texto est[aá] truncado|"
    r"el lote (?:contiene|es|tiene|solo)|solo lleg(?:aron|[oó]) \**\w+\** candidat|la lista no (?:alcanza|llega)|"
    r"hay pocos materiales en esta tanda|solo por falta de alternativas|las etiquetas (?:mencionan|indican)|"
    r"su valor para el radar)[^.!?]*[.!?]?", re.IGNORECASE)


def _quitar_por_linea(texto: str) -> str:
    """Igual que _quitar_frases_internas, línea por línea (los resúmenes de categoría
    tienen viñetas y encabezados sin punto que la expresión se comería)."""
    if not texto or not _FRASE_INTERNA_RE.search(texto):
        return texto or ""
    lineas = []
    for l in texto.split("\n"):
        if _FRASE_INTERNA_RE.search(l):
            l = _quitar_frases_internas(l)
            if l.strip() in ("", "-", "*"):
                continue
        lineas.append(l)
    return "\n".join(lineas).strip("\n")


def _quitar_frases_internas(texto: str) -> str:
    if not texto or not _FRASE_INTERNA_RE.search(texto):
        return texto or ""
    # Oración por oración: los enlaces internos llevan «?» y la expresión los partía.
    # Una oración que enlaza una entrada no se borra.
    partes = []
    for p in re.split(r"(?<=[.!?])\s+", texto.strip()):
        if "#item-" not in p and _FRASE_INTERNA_RE.search(p):
            # Si el comentario va tras un «;», se conserva el hecho que lo precede.
            clausulas = [c.strip() for c in p.split(";")]
            limpias = [c for c in clausulas if not _FRASE_INTERNA_RE.search(c)]
            if not limpias or len(clausulas) == 1:
                continue
            p = "; ".join(limpias).rstrip(" .") + "."
        partes.append(p)
    return " ".join(partes).strip()


def _safe_url(url):
    """Return url only if it uses an allowlisted scheme; else '' (blocks javascript:/data: etc.)."""
    if not url or not isinstance(url, str):
        return ""
    if url.strip().lower().startswith(_SAFE_URL_SCHEMES):
        return _sin_rastreadores(url.strip())
    return ""


_RASTREADORES = re.compile(r"^(?:utm_\w+|fbclid|gclid|dclid|msclkid|mc_cid|mc_eid|igshid|_hsenc|_hsmi)$", re.I)


def _sin_rastreadores(url: str) -> str:
    """16 dic: quita fbclid, utm_* y similares (La Paz llegó con fbclid)."""
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    partes = urlsplit(url)
    if not partes.query:
        return url
    query = [(k, v) for k, v in parse_qsl(partes.query, keep_blank_values=True) if not _RASTREADORES.match(k)]
    return urlunsplit(partes._replace(query=urlencode(query)))


def get_arxiv_notice(report_date: str) -> Optional[Dict[str, str]]:
    """
    Return notice for research page based on day of week.

    arXiv publishing schedule:
    - Announcements happen Sun-Thu at ~8PM ET
    - No announcements Friday or Saturday night
    - Saturday/Sunday reports have 0 arXiv papers (correct behavior)
    - Monday announcements cover all weekend submissions (Fri-Sun)

    Args:
        report_date: Date string in YYYY-MM-DD format

    Returns:
        Notice dict with type, title, message or None for regular weekdays
    """
    try:
        date_obj = datetime.strptime(report_date, '%Y-%m-%d')
        day_of_week = date_obj.strftime('%A')

        if day_of_week in ('Saturday', 'Sunday'):
            return {
                'type': 'info',
                'title': 'Edición de fin de semana',
                'message': 'arXiv no publica en fin de semana. Los papers de sábado y domingo entran en la edición del lunes.'
            }
        elif day_of_week == 'Monday':
            return {
                'type': 'info',
                'title': 'Edición del lunes',
                'message': "Por el calendario de arXiv, los papers de hoy cubren todo el fin de semana (de viernes a domingo)."
            }
    except ValueError:
        logger.warning(f"Invalid date format for arxiv notice: {report_date}")

    return None


def get_news_notice(report_date: str) -> Optional[Dict[str, str]]:
    """
    Return notice for news page for dates before collection began.

    News collection started on January 6th, 2026. Earlier dates may have
    incomplete or no news data.

    Args:
        report_date: Date string in YYYY-MM-DD format

    Returns:
        Notice dict with type, title, message or None for dates after collection started
    """
    NEWS_COLLECTION_START = '2026-01-06'
    try:
        if report_date < NEWS_COLLECTION_START:
            return {
                'type': 'info',
                'title': 'Cobertura limitada',
                'message': 'La recolección de noticias empezó el 6 de enero de 2026. Las fechas anteriores pueden estar incompletas.'
            }
    except ValueError:
        logger.warning(f"Invalid date format for news notice: {report_date}")

    return None


class JSONGenerator:
    """Generates JSON data files for the SPA frontend."""

    def __init__(self, output_dir: str, llm_model: Optional[str] = None,
                 llm_model_display: Optional[str] = None,
                 image_model: Optional[str] = None,
                 image_model_display: Optional[str] = None):
        """
        Initialize JSON generator.

        Args:
            output_dir: Base output directory (typically web/)
            llm_model: Raw model id that produced this run's analysis; stamped
                into summary.json so each day self-describes its engine
            llm_model_display: Human-facing model name for the same purpose
            image_model: Raw hero-image model id (same stamping contract)
            image_model_display: Human-facing name of the image model
        """
        self.output_dir = output_dir
        self.data_dir = os.path.join(output_dir, 'data')
        self.llm_model = llm_model
        self.llm_model_display = llm_model_display
        self.image_model = image_model
        self.image_model_display = image_model_display

        os.makedirs(self.data_dir, exist_ok=True)

        logger.info(f"Initialized JSON generator with output dir: {self.data_dir}")

    def generate_from_orchestrator_result(self, result: Dict[str, Any]) -> None:
        """
        Generate all JSON files from orchestrator result.

        Args:
            result: OrchestratorResult as dictionary
        """
        date = result.get('date', '')
        if not date:
            logger.error("No date in orchestrator result")
            return

        logger.info(f"Generating JSON data for date: {date}")

        # Create date-specific directory
        date_dir = os.path.join(self.data_dir, date)
        os.makedirs(date_dir, exist_ok=True)

        # Generate files
        self._generate_summary_json(date_dir, result)
        self._generate_category_files(date_dir, result)
        self._copy_hero_image(date_dir, date)
        self._update_date_index(result)

        logger.info(f"JSON generation complete for {date}")

    @staticmethod
    def _sanitize_edition(edition: Dict[str, Any]) -> Dict[str, Any]:
        """Plain-text edition notes with scheme-checked URLs (rendered as text, never HTML)."""
        def text(value: Any, limit: int = 1200) -> str:
            value = re.sub(r"<[^>]+>", "", str(value or ""))
            # 9 dic: las notas se pintan como texto plano (NotaEdicion.svelte), así que
            # las cursivas o negritas de markdown que pide el prompt salían con asteriscos.
            value = re.sub(r"\*{1,2}([^*\n]+?)\*{1,2}", r"\1", value)
            return " ".join(value.split())[:limit]

        notes = []
        for raw in edition.get('notas') or []:
            if not isinstance(raw, dict):
                continue
            senal = text(raw.get('senal'), 10).lower()
            if senal not in ('baja', 'media', 'alta'):
                continue
            via = None
            raw_via = raw.get('via')
            if isinstance(raw_via, dict) and _safe_url(raw_via.get('url')):
                via = {'url': _safe_url(raw_via.get('url')),
                       'source': display_source(text(raw_via.get('source'), 120), raw_via.get('url') or ''),
                       'published': text(raw_via.get('published'), 40)}
            notes.append({
                'item_id': text(raw.get('item_id'), 40),
                'category': text(raw.get('category'), 20),
                'title': text(raw.get('title'), 200),
                'url': _safe_url(raw.get('url')),
                'source': display_source(text(raw.get('source'), 120), raw.get('url') or ''),
                'published': text(raw.get('published'), 40),
                'que_paso': text(raw.get('que_paso')),
                'por_que_importa': text(raw.get('por_que_importa')),
                'pregunta_de_fondo': text(raw.get('pregunta_de_fondo'), 400) or None,
                'senal': senal,
                'verificacion': text(raw.get('verificacion'), 20) or 'sin_verificar',
                # 23 nov: la nota que llega por una red guarda la vía (post y fecha);
                # antes se perdía aquí y el sitio nunca la mostraba.
                'via': via,
                'fecha_tipo': text(raw.get('fecha_tipo'), 20) or 'publicacion',
            })
        return {'titular': text(edition.get('titular'), 200), 'notas': notes}

    def _published_ids(self, result: Dict[str, Any]) -> Dict[str, set]:
        """IDs que de verdad se publican, por categoría (después de los cortes)."""
        out: Dict[str, set] = {}
        for category, report in (result.get('category_reports') or {}).items():
            items, _ = self._published(category, report)
            out[category] = {str(getattr(i, 'id', None) or (i.get('id') if isinstance(i, dict) else '') or
                                 ((i.get('item') or {}).get('id') if isinstance(i, dict) else ''))
                             for i in items}
        return out

    _MD_INTERNAL = re.compile(r"\[([^\]]+)\]\(/\?date=([0-9-]{10})&(?:amp;)?category=(\w+)#item-([0-9a-fA-F]+)\)")
    _HTML_INTERNAL = re.compile(r'<a\s+[^>]*href="/\?date=([0-9-]{10})&(?:amp;)?category=(\w+)#item-([0-9a-fA-F]+)"[^>]*>(.*?)</a>', re.S)

    def _unlink_missing(self, text: str, date: str, known: Dict[str, set]) -> str:
        """27 nov: un enlace interno a una entrada que no se publica deja el texto sin
        destino (26 enlaces rotos en Redes). Se conserva el texto y se quita el enlace."""
        if not text or not known:
            return text

        def missing(d, cat, iid):
            return d == date and cat in known and iid not in known[cat]

        def md(m):
            if missing(m.group(2), m.group(3), m.group(4)):
                self._unlinked += 1
                return m.group(1)
            return m.group(0)

        def html(m):
            if missing(m.group(1), m.group(2), m.group(3)):
                self._unlinked += 1
                return m.group(4)
            return m.group(0)

        return self._HTML_INTERNAL.sub(html, self._MD_INTERNAL.sub(md, text))

    def _generate_summary_json(self, date_dir: str, result: Dict[str, Any]) -> None:
        """Generate summary.json with executive summary and top items."""
        category_reports = result.get('category_reports', {})
        known = self._published_ids(result)
        date = str(result.get('date', '') or '')
        self._unlinked = 0
        fix = lambda t: self._unlink_missing(t, date, known)  # noqa: E731

        # Build category summaries with only top items
        categories = {}
        for category, report in category_reports.items():
            all_items, themes = self._published(category, report)
            top_items = self._published(category, {'all_items': report.get('top_items', [])})[0][:10]
            category_summary = _quitar_por_linea(fix(report.get('category_summary', '')))
            categories[category] = {
                'count': len(all_items),
                'category_summary': category_summary,
                'category_summary_html': self._markdown_to_html(category_summary),
                'themes': themes,
                'top_items': self._simplify_items(top_items)
            }

        executive_summary = fix(result.get('executive_summary', ''))
        collection_status = result.get('collection_status', {})
        topics_in = []
        for t in result.get('top_topics', []) or []:
            if isinstance(t, dict):
                t = dict(t)
                for k in ('description', 'description_html'):
                    if isinstance(t.get(k), str):
                        t[k] = fix(t[k])
            topics_in.append(t)

        summary = {
            'date': result.get('date', ''),
            'coverage_date': result.get('coverage_date', ''),
            'coverage_start': result.get('coverage_start', ''),
            'coverage_end': result.get('coverage_end', ''),
            'executive_summary': executive_summary,
            'executive_summary_html': self._markdown_to_html(executive_summary),
            'top_topics': self._sanitize_top_topics(topics_in),
            'total_items_collected': result.get('total_items_collected', 0),
            'total_items_analyzed': result.get('total_items_analyzed', 0),
            'collection_status': self._format_collection_status(collection_status),
            # Non-fatal failures that left this report thinner than intended
            # (lost analysis batches, unenriched summaries). Published so the
            # validator, the watchdog and the site can all see that a day was
            # degraded rather than having to infer it. Empty on a clean run.
            'degradations': [str(note) for note in (result.get('degradations') or [])],
            'edition': self._sanitize_edition(result.get('edition') or {}),
            'hero_image_url': result.get('hero_image_url'),
            'hero_image_prompt': result.get('hero_image_prompt'),
            'hero_image_usage': result.get('hero_image_usage'),
            'hero_image': self._sanitize_hero_image(result.get('hero_image')),
            'generated_at': result.get('generated_at', datetime.now().isoformat()),
            'categories': categories
        }

        # Per-day model attribution. Only stamped when the caller knows the
        # engine (live pipeline runs); offline regens of old days stay clean
        # rather than claiming a model they cannot verify. Content and hero
        # image are attributed separately -- they are different models.
        if self.llm_model:
            summary['llm_model'] = self.llm_model
        if self.llm_model_display:
            summary['llm_model_display'] = self.llm_model_display
        if self.image_model:
            summary['image_model'] = self.image_model
        if self.image_model_display:
            summary['image_model_display'] = self.image_model_display

        output_path = os.path.join(date_dir, 'summary.json')
        self._write_json(output_path, summary)
        logger.info(f"Generated summary.json ({self._file_size_kb(output_path)} KB)")

    @staticmethod
    def _published(category: str, report: Dict[str, Any]):
        """Entradas y temas que se publican. En Redes se deja fuera lo ajeno al
        radar, lo de puntaje mínimo y los posts sin texto (generators/social_filter.py)."""
        items = report.get('all_items', []) or []
        themes = merge_themes(report.get('themes', []) or [])
        # 28 dic: «Ambas notas solo tienen el titular disponible…» en la descripción de un tema.
        themes = [{**t, 'description': _quitar_por_linea(t['description'])}
                  if isinstance(t, dict) and isinstance(t.get('description'), str) else t for t in themes]
        if category != 'social':
            return items, themes
        kept = social_filter.publishable(items)
        if len(kept) != len(items):
            logger.info("Redes: %s de %s entradas se publican (ajenas, puntaje bajo o sin texto)",
                        len(kept), len(items))
        return kept, social_filter.publishable_themes(themes)

    def _generate_category_files(self, date_dir: str, result: Dict[str, Any]) -> None:
        """Generate individual category JSON files."""
        category_reports = result.get('category_reports', {})
        report_date = result.get('date', '')

        known = self._published_ids(result)
        self._unlinked = getattr(self, '_unlinked', 0)
        for category, report in category_reports.items():
            all_items, themes = self._published(category, report)
            category_summary = _quitar_por_linea(self._unlink_missing(report.get('category_summary', ''),
                                                    str(result.get('date', '') or ''), known))

            category_data = {
                'category': category,
                'date': report_date,
                'category_summary': category_summary,
                'category_summary_html': self._markdown_to_html(category_summary),
                'themes': themes,
                'total_items': len(all_items),
                'items': self._simplify_items(all_items)
            }

            # Add notice for research category on weekends/Mondays
            if category == 'research':
                notice = get_arxiv_notice(report_date)
                if notice:
                    category_data['notice'] = notice

            # Add notice for news category before collection started
            if category == 'news':
                notice = get_news_notice(report_date)
                if notice:
                    category_data['notice'] = notice

            output_path = os.path.join(date_dir, f'{category}.json')
            self._write_json(output_path, category_data)
            logger.info(f"Generated {category}.json ({self._file_size_kb(output_path)} KB, {len(all_items)} items)")

    _FOCUS_RE = re.compile(r'^\d{1,3}(\.\d+)?% \d{1,3}(\.\d+)?%$')

    def _sanitize_hero_image(self, hero: Any) -> Optional[Dict[str, Any]]:
        """Imagen v3.2: solo rutas locales /data/…, foco válido y texto plano."""
        if not isinstance(hero, dict) or not str(hero.get('light_url') or '').startswith('/data/'):
            return None
        out: Dict[str, Any] = {}
        for key in ('light_url', 'dark_url', 'thumb_url'):
            value = str(hero.get(key) or '')
            if value.startswith('/data/') and '..' not in value:
                out[key] = value
        focus = str(hero.get('focus') or '').strip()
        out['focus'] = focus if self._FOCUS_RE.match(focus) else '50% 45%'
        out['tecnica'] = 'grabado' if hero.get('tecnica') == 'grabado' else 'mosaico'
        for key in ('motivo', 'alt', 'modelo'):
            value = re.sub(r'<[^>]*>', '', str(hero.get(key) or '')).strip()
            if value:
                out[key] = value[:300]
        if hero.get('archivo') is True:
            out['archivo'] = True
        return out

    def _copy_hero_image(self, date_dir: str, date: str) -> None:
        """Copy hero image - no-op since we now serve from single data dir."""
        pass

    def _update_date_index(self, result: Dict[str, Any]) -> None:
        """Update the master index.json with this date."""
        index_path = os.path.join(self.data_dir, 'index.json')

        # Load existing index or create new
        if os.path.exists(index_path):
            with open(index_path, 'r', encoding='utf-8') as f:
                index = json.load(f)
        else:
            index = {'version': '1.0', 'dates': []}

        date = result.get('date', '')
        category_reports = result.get('category_reports', {})

        # Build date entry
        date_entry = {
            'date': date,
            'total_items': result.get('total_items_analyzed', 0),
            'categories': {}
        }
        # v3.2: el archivo lista cada edición con su titular y su miniatura.
        edition = self._sanitize_edition(result.get('edition') or {})
        if edition.get('titular'):
            date_entry['titular'] = edition['titular']
        try:
            is_sunday = datetime.strptime(date, '%Y-%m-%d').weekday() == 6
        except ValueError:
            is_sunday = False
        date_entry['tipo'] = 'domingo' if is_sunday else 'diario'
        hero = self._sanitize_hero_image(result.get('hero_image'))
        if hero and hero.get('thumb_url'):
            date_entry['hero_thumb'] = hero['thumb_url']
            # Para la cuadrícula del archivo: motivo y texto alternativo de la miniatura.
            for key, field in (('motivo', 'hero_motivo'), ('alt', 'hero_alt')):
                if hero.get(key):
                    date_entry[field] = hero[key]

        for category, report in category_reports.items():
            all_items = report.get('all_items', [])
            category_file = os.path.join(self.data_dir, date, f'{category}.json')
            file_size = os.path.getsize(category_file) if os.path.exists(category_file) else 0

            date_entry['categories'][category] = {
                'count': len(all_items),
                'file_size': file_size
            }

        # Update or add date entry
        existing_idx = next(
            (i for i, d in enumerate(index['dates']) if d['date'] == date),
            None
        )
        if existing_idx is not None:
            index['dates'][existing_idx] = date_entry
        else:
            index['dates'].append(date_entry)

        # Sort by date descending
        index['dates'].sort(key=lambda x: x['date'], reverse=True)
        index['latestDate'] = index['dates'][0]['date'] if index['dates'] else None
        index['generatedAt'] = datetime.now().isoformat()
        index['totalDates'] = len(index['dates'])

        # Current-model attribution for the SPA (header/footer/about/meta).
        # `since` is the report date on which the model first ran: a same-model
        # rerun keeps the original date, a switch rolls it forward. The report
        # date is used instead of wall-clock so offline regens of old days can
        # never move the switch point.
        if self.llm_model:
            existing = index.get('current_model')
            if existing and existing.get('id') == self.llm_model:
                current = dict(existing)
                if self.llm_model_display:
                    current['display_name'] = self.llm_model_display
            else:
                current = {
                    'id': self.llm_model,
                    'display_name': self.llm_model_display or self.llm_model,
                    'since': date,
                }
            index['current_model'] = current

        self._write_json(index_path, index)
        logger.info(f"Updated index.json with {len(index['dates'])} dates")

    def _simplify_items(self, items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Simplify item structure for frontend consumption.

        Flattens the nested item structure, deduplicates by ID, and removes
        extended thinking to reduce file size.
        """
        simplified = []
        seen_ids = set()  # Track seen IDs for deduplication

        for item in items:
            # Handle both nested (item.item) and flat structures
            if 'item' in item and isinstance(item['item'], dict):
                base = item['item']
                simplified_item = {
                    'id': base.get('id', ''),
                    'title': base.get('title', ''),
                    'content': base.get('content', ''),
                    'url': _safe_url(base.get('url', '')),
                    'author': base.get('author', ''),
                    'published': base.get('published', ''),
                    'source': base.get('source', ''),
                    'source_type': base.get('source_type', ''),
                    'tags': base.get('tags', []),
                    'summary': _quitar_frases_internas(item.get('summary', '')),
                    'importance_score': item.get('importance_score', 50),
                    'reasoning': item.get('reasoning', ''),
                    'themes': item.get('themes', []),
                    'continuation': item.get('continuation'),  # Story continuation info
                    'freshness': base.get('metadata', {}).get('freshness')
                }
            else:
                # Flat structure
                simplified_item = {
                    'id': item.get('id', ''),
                    'title': item.get('title', ''),
                    'content': item.get('content', ''),
                    'url': _safe_url(item.get('url', '')),
                    'author': item.get('author', ''),
                    'published': item.get('published', ''),
                    'source': item.get('source', ''),
                    'source_type': item.get('source_type', ''),
                    'tags': item.get('tags', []),
                    'summary': _quitar_frases_internas(item.get('summary', item.get('llm_summary', ''))),
                    'importance_score': item.get('importance_score', 50),
                    'reasoning': item.get('reasoning', ''),
                    'themes': item.get('themes', []),
                    'continuation': item.get('continuation'),  # Story continuation info
                    'freshness': item.get('metadata', {}).get('freshness') or item.get('freshness')
                }

            if not simplified_item.get('freshness'):
                simplified_item.pop('freshness', None)
            simplified_item['source'] = display_source(simplified_item.get('source', ''),
                                                       simplified_item.get('url', '') or '')
            # 25 nov: los recolectores ponen "Unknown" cuando el feed no trae autor; en
            # el sitio no se muestra un autor que no existe.
            simplified_item['author'] = clean_author(simplified_item.get('author'), simplified_item['source'])
            for key in ('title', 'title_original'):
                if isinstance(simplified_item.get(key), str):
                    simplified_item[key] = strip_title_suffix(simplified_item[key], simplified_item['source'])

            # Un hecho, una entrada: otros medios que contaron lo mismo (agents/same_story.py).
            meta = (item['item'] if isinstance(item.get('item'), dict) else item).get('metadata') or {}
            also = [
                {'source': display_source(str(a.get('source') or '')[:120], a.get('url', '') or ''),
                 'url': _safe_url(a.get('url', '')), 'title': str(a.get('title') or '')[:300]}
                for a in (meta.get('tambien_en') or []) if isinstance(a, dict)
            ] if isinstance(meta, dict) else []
            # Un medio una vez por grupo (25 nov: The Register salía dos veces).
            seen_src, uniq = {simplified_item['source'].lower()}, []
            for a in also:
                if a['url'] and a['source'].lower() not in seen_src:
                    seen_src.add(a['source'].lower())
                    uniq.append(a)
            also = uniq
            if also:
                simplified_item['tambien_en'] = also

            # Radar en español: el título que escribe el análisis va al frente y el
            # original (casi siempre en inglés) se conserva para "Ver texto original".
            titulo = re.sub(r'<[^>]*>', '', str(item.get('titulo') or '')).strip()
            original = simplified_item.get('title', '')
            if titulo and titulo != original:
                simplified_item['title'] = titulo[:300]
                simplified_item['title_original'] = original

            # Convert summary and content to HTML for frontend rendering
            simplified_item['summary_html'] = self._markdown_to_html(simplified_item.get('summary', ''))
            simplified_item['content_html'] = self._markdown_to_html(simplified_item.get('content', ''))

            # Skip duplicates by ID
            item_id = simplified_item.get('id', '')
            if item_id:
                if item_id in seen_ids:
                    continue
                seen_ids.add(item_id)

            simplified.append(simplified_item)

        return simplified

    def _write_json(self, path: str, data: Any) -> None:
        """Write JSON to file with consistent formatting."""
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def _file_size_kb(self, path: str) -> float:
        """Get file size in KB."""
        if os.path.exists(path):
            return round(os.path.getsize(path) / 1024, 1)
        return 0.0

    def _format_collection_status(self, status: Dict[str, Any]) -> Dict[str, Any]:
        """
        Format collection status for frontend display.

        Returns structured data including:
        - overall: 'success' | 'partial' | 'failed'
        - sources: list of source statuses
        - warnings: human-readable warning messages
        """
        if not status:
            return {'overall': 'unknown', 'sources': [], 'warnings': []}

        sources = []
        warnings = []
        has_failures = False
        has_partial = False

        # Main sources (not sub-platforms)
        main_sources = ['news', 'research', 'social', 'reddit']

        for source in main_sources:
            source_status = status.get(source, {})
            status_val = source_status.get('status', 'unknown')
            count = source_status.get('count', 0)
            error = source_status.get('error')

            sources.append({
                'name': source,
                'display_name': source.capitalize(),
                'status': status_val,
                'count': count,
                'error': error
            })

            if status_val == 'failed':
                has_failures = True
                warnings.append(f"{source.capitalize()} collection failed: {error}")
            elif status_val == 'partial':
                has_partial = True
                warnings.append(f"{source.capitalize()} had partial collection: {error}")

        # Add social platform breakdown as sub-sources
        social_platforms = []
        for key, val in status.items():
            if key.startswith('social_'):
                platform_name = key.replace('social_', '')
                status_val = val.get('status', 'unknown')
                count = val.get('count', 0)
                error = val.get('error')

                social_platforms.append({
                    'name': platform_name,
                    'display_name': platform_name.capitalize(),
                    'status': status_val,
                    'count': count,
                    'error': error
                })

                if status_val == 'failed':
                    has_failures = True
                    warnings.append(f"{platform_name.capitalize()} collection failed: {error}")
                elif status_val == 'partial':
                    has_partial = True
                    warnings.append(f"{platform_name.capitalize()} had partial collection: {error}")

        # Determine overall status
        if has_failures:
            overall = 'partial' if any(s['status'] == 'success' for s in sources) else 'failed'
        elif has_partial:
            overall = 'partial'
        else:
            overall = 'success'

        return {
            'overall': overall,
            'sources': sources,
            'social_platforms': social_platforms if social_platforms else None,
            'warnings': warnings
        }

    def _sanitize_html(self, html: str) -> str:
        """
        Sanitize HTML to prevent XSS attacks.

        Uses nh3 (a Rust-based HTML sanitizer) with an allowlist approach.
        Only explicitly permitted tags and attributes are allowed.
        Blocks javascript:, data: URLs.
        """
        if not html:
            return ''

        return nh3.clean(
            html,
            tags=ALLOWED_TAGS,
            attributes=ALLOWED_ATTRIBUTES,
            link_rel="noopener noreferrer",
            url_schemes={'http', 'https', 'mailto'},
        )

    def _sanitize_top_topics(self, topics: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Sanitize the HTML field of each top topic through nh3, matching other *_html fields.

        description_html is built upstream by a bare regex (orchestrator._markdown_links_to_html)
        with no scheme check or escaping; run it through _sanitize_html so the published
        summary.json cannot carry unsanitized markup (CWE-79 defense layer).
        """
        sanitized = []
        for topic in topics:
            t = dict(topic)
            if t.get('description_html'):
                t['description_html'] = self._sanitize_html(t['description_html'])
            sanitized.append(t)
        return sanitized

    def _markdown_to_html(self, text: str) -> str:
        """
        Convert markdown formatting to HTML for summaries.

        Handles:
        - [text](url) -> <a> (internal vs external links)
        - **bold** -> <strong>
        - #### headers -> <h4>
        - - bullet lists -> <ul><li>
        - Paragraphs (double newlines)

        Output is sanitized to prevent XSS attacks.
        """
        if not text:
            return ''

        def link_replacer(match):
            link_text, url = match.groups()
            if url.startswith('/') or url.startswith('#'):
                # Internal link - no target="_blank"
                return f'<a href="{url}" class="internal-link">{link_text}</a>'
            else:
                # External link - opens in new tab
                return f'<a href="{url}" target="_blank" rel="noopener noreferrer">{link_text}</a>'

        def convert_inline(line: str) -> str:
            # Convert links before bold so existing **markers inside link labels**
            # remain visible to the bold parser without letting unmatched markers
            # bleed into later lines.
            line = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', link_replacer, line)
            # Bold before italic: ** must be consumed before a lone * is considered.
            line = _apply_bold(line)
            line = _apply_italic(line)
            return _apply_code(line)

        text = '\n'.join(convert_inline(line) for line in text.split('\n'))

        # Convert markdown headers to HTML (h2-h4)
        text = re.sub(r'^####\s+(.+)$', r'<h4>\1</h4>', text, flags=re.MULTILINE)
        text = re.sub(r'^###\s+(.+)$', r'<h3>\1</h3>', text, flags=re.MULTILINE)
        text = re.sub(r'^##\s+(.+)$', r'<h2>\1</h2>', text, flags=re.MULTILINE)

        # Convert bullet lists to <ul><li>
        lines = text.split('\n')
        in_list = False
        result = []

        for line in lines:
            stripped = line.strip()
            if stripped.startswith('- '):
                if not in_list:
                    result.append('<ul>')
                    in_list = True
                # Handle the bullet content (may contain HTML like <strong>)
                bullet_content = stripped[2:]
                result.append(f'<li>{bullet_content}</li>')
            else:
                if in_list:
                    result.append('</ul>')
                    in_list = False
                if stripped:
                    # Check if it's already an HTML tag (like h4)
                    if stripped.startswith(('<h2>', '<h3>', '<h4>', '<ul>')):
                        result.append(stripped)
                    else:
                        result.append(f'<p>{stripped}</p>')

        # Close any open list
        if in_list:
            result.append('</ul>')

        html = '\n'.join(result)

        # Sanitize before returning to prevent XSS
        return self._sanitize_html(html)

    def get_all_dates(self) -> List[str]:
        """Get list of all dates with data (for search indexing)."""
        index_path = os.path.join(self.data_dir, 'index.json')
        if os.path.exists(index_path):
            with open(index_path, 'r', encoding='utf-8') as f:
                index = json.load(f)
                return [d['date'] for d in index.get('dates', [])]
        return []

    def get_date_data(self, date: str) -> Optional[Dict[str, Any]]:
        """Load all data for a specific date (for search indexing)."""
        date_dir = os.path.join(self.data_dir, date)
        if not os.path.exists(date_dir):
            return None

        data = {'date': date, 'categories': {}}

        for category in ['news', 'research', 'social', 'reddit']:
            category_path = os.path.join(date_dir, f'{category}.json')
            if os.path.exists(category_path):
                with open(category_path, 'r', encoding='utf-8') as f:
                    data['categories'][category] = json.load(f)

        return data


if __name__ == '__main__':
    import sys

    if len(sys.argv) < 3:
        print("Usage: python json_generator.py <result_file> <output_dir>")
        sys.exit(1)

    result_file = sys.argv[1]
    output_dir = sys.argv[2]

    logging.basicConfig(level=logging.INFO)

    with open(result_file, 'r', encoding='utf-8') as f:
        result = json.load(f)

    generator = JSONGenerator(output_dir)
    generator.generate_from_orchestrator_result(result)

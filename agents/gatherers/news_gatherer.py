"""
News Gatherer - Collects news articles from RSS feeds and linked articles.

Combines RSS collection with smart link following from social media posts.
"""

import asyncio
import logging
import os
import re
from urllib.parse import urljoin, urlparse
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import feedparser
import requests
from dateutil import parser as date_parser

from ..base import BaseGatherer, CollectedItem, deduplicate_items, step_label_for_url
from ..llm_client import AnthropicClient
from .link_follower import LinkFollower
from . import feed_cache, identity_filter
from .regulator_sources import SeenCache, collect as collect_regulators, load_empresas, load_regulators
from generators.source_names import clean_source

logger = logging.getLogger(__name__)

NEWS_USER_AGENT = os.getenv(
    "NEWS_USER_AGENT",
    os.getenv("REDDIT_USER_AGENT", "AI-News-Aggregator/1.0")
)
PIPELINE_PROXY_URL = (
    os.getenv("PIPELINE_PROXY_URL")
    or os.getenv("ALL_PROXY")
    or os.getenv("HTTPS_PROXY")
    or os.getenv("HTTP_PROXY")
)


class NewsGatherer(BaseGatherer):
    """
    Gathers news articles from RSS feeds and linked articles from social posts.

    This gatherer:
    1. Collects articles from configured RSS feeds
    2. Uses LinkFollower to extract articles linked in social media posts
    3. Deduplicates across both sources
    """

    def __init__(
        self,
        config_dir: str = './config',
        data_dir: str = './data',
        lookback_hours: int = 24,
        target_date: Optional[str] = None,
        llm_client: Optional[AnthropicClient] = None,
        max_workers: int = 10,
        prompt_accessor=None
    ):
        super().__init__(config_dir, data_dir, lookback_hours, target_date)

        self.llm_client = llm_client
        self.max_workers = max_workers
        self.link_follower = LinkFollower(llm_client=llm_client, prompt_accessor=prompt_accessor)
        _feed_headers = {
            "User-Agent": NEWS_USER_AGENT,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
        }
        # Proxied session (default route). Used unless a feed is tagged proxy=off.
        self.feed_session = requests.Session()
        self.feed_session.headers.update(_feed_headers)
        # Direct session: never carries the proxy, and ignores ambient *_PROXY env
        # (trust_env=False) so a feed tagged proxy=off truly bypasses Mullvad.
        self.direct_session = requests.Session()
        self.direct_session.headers.update(_feed_headers)
        self.direct_session.trust_env = False
        if PIPELINE_PROXY_URL:
            self.feed_session.proxies.update({
                "http": PIPELINE_PROXY_URL,
                "https": PIPELINE_PROXY_URL,
            })
            logger.info("News gatherer using configured pipeline proxy for RSS")

        # Load RSS feeds (with optional per-feed routing directives)
        self.feed_specs = self.load_config_feeds('rss_feeds.txt')
        self.feeds = [spec.url for spec in self.feed_specs]
        if not self.feeds:
            logger.warning("No RSS feeds configured")
        # Recolección continua (scripts/snapshot_feeds.py, cada 6 h): vacía si no existe.
        self.feed_cache = feed_cache.load()

        # Reguladores sin RSS (config/regulators.txt), vía página de prensa o Google News.
        self.regulators = load_regulators(config_dir)
        # Empresas observadas (config/empresas.txt): bancos, retail, aerolíneas y
        # plataformas, buscadas por nombre en Google News.
        self.empresas = load_empresas(config_dir)

    @property
    def category(self) -> str:
        return 'news'

    async def gather(self, social_posts: Optional[List[CollectedItem]] = None) -> List[CollectedItem]:
        """
        Gather news articles from RSS and linked articles.

        Args:
            social_posts: Optional list of social posts to extract links from.

        Returns:
            List of collected news articles.
        """
        all_articles = []

        # Phase 1: Collect from RSS feeds
        # Timed as just the RSS stage: the replay row is labelled "RSS feeds", and the
        # link-following below is a different kind of work on a different input.
        logger.info(f"Collecting from {len(self.feeds)} RSS feeds")
        with self.time_source('news'):
            rss_articles = await self._collect_rss()
        all_articles.extend(rss_articles)
        logger.info(f"Collected {len(rss_articles)} articles from RSS")

        # Phase 1b: Regulators without usable RSS
        if self.regulators:
            logger.info(f"Collecting from {len(self.regulators)} regulators")
            with self.time_source('regulators'):
                regulator_articles = await asyncio.get_event_loop().run_in_executor(
                    None, self._collect_regulators
                )
            self.source_counts['regulators'] = len(regulator_articles)
            all_articles.extend(regulator_articles)
            logger.info(f"Collected {len(regulator_articles)} regulator items")

        # Phase 1c: Empresas observadas (cobertura de prensa y comunicados propios)
        if self.empresas:
            logger.info(f"Collecting news about {len(self.empresas)} watched companies")
            with self.time_source('empresas'):
                empresa_articles = await asyncio.get_event_loop().run_in_executor(
                    None, self._collect_empresas
                )
            self.source_counts['empresas'] = len(empresa_articles)
            all_articles.extend(empresa_articles)
            logger.info(f"Collected {len(empresa_articles)} watched-company items")

        # Phase 2: Extract linked articles from social posts
        if social_posts:
            logger.info(f"Processing {len(social_posts)} social posts for linked articles")
            linked_articles = await self.link_follower.process_social_posts(
                social_posts,
                self.start_time,
                self.end_time
            )
            all_articles.extend(linked_articles)
            logger.info(f"Extracted {len(linked_articles)} linked articles")

        # Deduplicate by URL
        unique_articles = deduplicate_items(all_articles)
        logger.info(f"Total unique news articles: {len(unique_articles)}")

        # Save to file
        self.save_to_file(unique_articles, f'news_{self.target_date}.json')

        return unique_articles

    async def _collect_rss(self) -> List[CollectedItem]:
        """Collect articles from RSS feeds."""
        loop = asyncio.get_event_loop()

        def fetch_timed(spec):
            """One feed, timed as its own replay step.

            Labelled by host, never by URL -- see `step_label_for_url`.
            """
            with self.time_step('news', step_label_for_url(getattr(spec, 'url', spec))) as step:
                articles = self._fetch_feed(spec)
                step.items = len(articles)
                return articles

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            tasks = [
                loop.run_in_executor(executor, fetch_timed, spec)
                for spec in self.feed_specs
            ]
            results = await asyncio.gather(*tasks)

        # Flatten results
        articles = []
        for result in results:
            articles.extend(result)

        return articles

    @staticmethod
    def _sanitize_xml(content: bytes) -> bytes:
        content = re.sub(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b"", content or b"")
        return re.sub(rb"&(?!#?\w{1,10};)", b"&amp;", content)

    def _reparse_tolerant(self, session, feed_url: str, content: bytes):
        parsed = feedparser.parse(self._sanitize_xml(content))
        if parsed.entries:
            logger.info(f"Feed con XML mal formado recuperado al limpiarlo: {feed_url}")
            return parsed
        try:
            time.sleep(5)
            again = session.get(feed_url, timeout=30)
            again.raise_for_status()
            parsed = feedparser.parse(self._sanitize_xml(again.content))
        except requests.RequestException as e:
            logger.warning(f"FUENTE SIN ENTRADAS: {feed_url} (reintento falló: {e})")
            return parsed
        if not parsed.entries:
            logger.warning(f"FUENTE SIN ENTRADAS: {feed_url} (XML mal formado tras reintentar)")
        return parsed

    def _fetch_feed(self, feed) -> List[CollectedItem]:
        """Fetch and parse a single RSS feed.

        Accepts a FeedSpec (preferred) or a bare URL string. When a proxy is
        configured, feeds tagged proxy=off are fetched via the direct session.
        """
        articles = []

        # Accept either a FeedSpec or a plain URL for backward compatibility.
        feed_url = getattr(feed, 'url', feed)
        use_proxy = getattr(feed, 'use_proxy', None)
        filtro = getattr(feed, 'filtro', None)
        filtered_out = 0
        descartes: Dict[str, int] = {}
        # Default: proxied session (which only carries a proxy if one is set).
        # proxy=off -> direct session that bypasses the proxy entirely.
        session = self.direct_session if use_proxy is False else self.feed_session

        rows: List[dict] = []
        feed_title = ''
        try:
            logger.debug(f"Fetching feed: {feed_url} (proxy={'direct' if use_proxy is False else 'default'})")
            # Reintento: algunos sitios (INCIBE) rechazan una de cada dos visitas con
            # una redirección de seguridad.
            # 16 dic: INCIBE colgó la recolección 20 min con «Exceeded 30 redirects» en
            # cada intento. Tope de 5 redirecciones, sin reintento si se excede, y un
            # plazo total de 90 s por feed.
            session.max_redirects = 5
            inicio = time.monotonic()
            for attempt in range(3):
                try:
                    response = session.get(feed_url, timeout=30)
                    response.raise_for_status()
                    break
                except requests.TooManyRedirects:
                    raise
                except requests.RequestException:
                    if attempt == 2 or time.monotonic() - inicio > 90:
                        raise
                    time.sleep(2)
            parsed = feedparser.parse(
                response.content,
                response_headers={
                    "content-type": response.headers.get("content-type", "")
                }
            )

            if parsed.bozo and not parsed.entries:
                # 2 dic: ID Tech Wire devolvió XML mal formado y trajo 0 entradas (se perdió
                # lo de Australia). Se limpia el XML y, si sigue vacío, se pide otra vez.
                parsed = self._reparse_tolerant(session, feed_url, response.content)

            if parsed.bozo:
                # CharacterEncodingOverride is benign - feedparser handles it correctly
                exc = parsed.bozo_exception
                if exc and 'CharacterEncodingOverride' in type(exc).__name__:
                    logger.debug(f"Feed encoding override for {feed_url}: {exc}")
                else:
                    logger.warning(f"Feed warning for {feed_url}: {exc}")

            feed_title = (parsed.feed.get('title') or '').strip()
            for entry in parsed.entries:
                try:
                    if hasattr(entry, 'content'):
                        content = entry.content[0].value
                    elif hasattr(entry, 'summary'):
                        content = entry.summary
                    elif hasattr(entry, 'description'):
                        content = entry.description
                    else:
                        content = ''
                    rows.append({
                        'link': urljoin(feed_url, entry.get('link', '') or ''),
                        'title': entry.get('title', 'No Title'),
                        'content': content,
                        'author': entry.get('author', 'Unknown'),
                        'published': self._parse_date(
                            entry.get('published_parsed') or entry.get('updated_parsed')),
                        'tags': [tag.term for tag in entry.get('tags', [])],
                        'summary': entry.get('summary', '')[:500],
                    })
                except Exception as e:
                    logger.error(f"Error processing entry from {feed_url}: {e}")
        except Exception as e:
            logger.error(f"Error fetching feed {feed_url}: {e}")

        # Recolección continua (feed_cache): lo que el feed mostró en las últimas
        # horas y ya no trae (solo muestra sus 10 más recientes). Si el feed falla
        # ahora, queda lo guardado.
        cached = feed_cache.cached_rows(getattr(self, "feed_cache", None) or {}, feed_url, {r['link'] for r in rows})
        if cached:
            logger.info(f"Recolección continua: {len(cached)} entradas guardadas de {feed_url}")
        rows.extend(cached)

        # Sin título en el feed (p. ej. Infosecurity Magazine): el dominio, no
        # "Unknown Source".
        feed_title = feed_title or feed_cache.feed_title(getattr(self, "feed_cache", None) or {}, feed_url) or (
            urlparse(feed_url).netloc.removeprefix('www.') or 'Fuente sin nombre'
        )

        for row in rows:
            try:
                pub_date = row['published']

                # Skip if outside date range
                if not self.is_in_date_range(pub_date):
                    continue

                # Strip HTML tags from content
                content_text = re.sub(r'<[^>]+>', '', row['content'] or '')

                title = row['title']
                url = row['link']

                if identity_filter.is_sponsored(title, row.get('author') or '', content_text):
                    filtered_out += 1
                    descartes['patrocinado'] = descartes.get('patrocinado', 0) + 1
                    continue
                # Política B (27 nov): ni el sitio ni la firma de un proveedor de
                # identidad, fraude o verificación (config/proveedores.txt).
                if identity_filter.is_identity_vendor(url, row.get('author') or ''):
                    filtered_out += 1
                    descartes['proveedor'] = descartes.get('proveedor', 0) + 1
                    logger.info(f"  Proveedor (política B) descartado: {title[:90]}")
                    continue

                # Fuentes ruidosas: solo entradas con tema de identidad.
                if filtro and not identity_filter.matches_feed_entry(
                    filtro, title, content_text
                ):
                    filtered_out += 1
                    continue

                article = CollectedItem(
                    id=self.generate_id(url, title),
                    title=title,
                    content=content_text,
                    url=url,
                    author=row['author'],
                    published=pub_date.isoformat(),
                    source=feed_title,
                    source_type='rss',
                    tags=row['tags'],
                    metadata={
                        'feed_url': feed_url,
                        'raw_summary': row['summary']
                    },
                    keywords=self.extract_keywords(f"{title} {content_text}")
                )

                articles.append(article)

            except Exception as e:
                logger.error(f"Error processing entry from {feed_url}: {e}")

        if filtered_out:
            detalle = f" (de ellas {descartes})" if descartes else ""
            logger.info(f"filtro=identidad descartó {filtered_out} entradas de {feed_url}{detalle}")
        logger.debug(f"Collected {len(articles)} articles from {feed_url}")

        return articles

    # Máximo de notas por empresa y corrida (EMPRESAS_MAX_POR_EMPRESA).
    EMPRESAS_MAX = int(os.getenv("EMPRESAS_MAX_POR_EMPRESA", "4"))

    def _collect_empresas(self) -> List[CollectedItem]:
        """Notas sobre empresas observadas (source_type 'empresa').

        Son el SUJETO de la nota, nunca una fuente de análisis: lo que diga la
        empresa se atribuye ("según la empresa"). Llegan por Google News, así que
        casi siempre son notas de prensa sobre la empresa, no su comunicado.
        """
        seen = SeenCache(Path(self.data_dir) / 'empresas_seen.json')
        session = requests.Session()
        if PIPELINE_PROXY_URL:
            session.proxies.update({"http": PIPELINE_PROXY_URL, "https": PIPELINE_PROXY_URL})
        try:
            stats: Dict[str, Any] = {}
            found = collect_regulators(
                self.empresas, self.start_time, self.end_time,
                session=session, seen=seen, today=self.report_date,
                max_per_spec=self.EMPRESAS_MAX, stats=stats,
            )
            self._degradacion_google("empresas observadas", stats)
        except Exception as e:  # never let this source break the news phase
            logger.error(f"Watched-company collection failed: {e}")
            self.note_degradation("empresas observadas: falló la recolección")
            return []
        seen.save(self.report_date)

        items = []
        for it in found:
            # 25 nov: la fuente visible es el medio que publicó la nota, nunca la
            # etiqueta de la búsqueda (una nota de Teletica salió como "Banco de Costa
            # Rica (BCR)"). La empresa observada va solo en metadata y en el contexto
            # que lee el análisis, no en el texto publicado.
            outlet = clean_source(it.outlet) if it.outlet else ""
            if not outlet:
                outlet = clean_source((urlparse(it.url).hostname or "").removeprefix("www."))
            items.append(CollectedItem(
                id=self.generate_id(it.url, it.title),
                title=it.title,
                content=it.title,
                url=it.url,
                author="",
                published=it.published.isoformat(),
                source=outlet or it.spec.label,
                source_type='empresa',
                tags=['empresa observada', it.spec.country],
                metadata={
                    'empresa': it.spec.name,
                    'busqueda': it.spec.label,
                    'country': it.spec.country,
                    'via': 'google_news',
                },
                keywords=self.extract_keywords(it.title),
            ))
        return items

    def _degradacion_google(self, bloque: str, stats: Dict[str, Any]) -> None:
        """21 dic: Google News dio 503 en todas las búsquedas y la recolección salió
        «success». Si falla la mitad o más, queda como degradación (la ven el sitio, la
        revisión técnica y el lint)."""
        n, k = int(stats.get("consultas") or 0), int(stats.get("fallidas") or 0)
        if n and k:
            logger.warning(f"{bloque}: Google News no respondió en {k} de {n} búsquedas")
        if n and k * 2 >= n:
            self.note_degradation(f"{bloque}: Google News no respondió ({k} de {n} búsquedas)")

    def _collect_regulators(self) -> List[CollectedItem]:
        """Collect regulator press items as CollectedItems (source_type 'regulator')."""
        seen = SeenCache(Path(self.data_dir) / 'regulators_seen.json')
        session = requests.Session()
        if PIPELINE_PROXY_URL:
            session.proxies.update({"http": PIPELINE_PROXY_URL, "https": PIPELINE_PROXY_URL})

        def note(spec, found):
            logger.debug(f"Regulator {spec.label}: {found} items")

        try:
            stats: Dict[str, Any] = {}
            found = collect_regulators(
                self.regulators, self.start_time, self.end_time,
                session=session, seen=seen, today=self.report_date, on_spec=note, stats=stats,
            )
            self._degradacion_google("reguladores", stats)
        except Exception as e:  # never let this source break the news phase
            logger.error(f"Regulator collection failed: {e}")
            self.note_degradation("reguladores: falló la recolección")
            return []
        seen.save(self.report_date)

        items = []
        for it in found:
            items.append(CollectedItem(
                id=self.generate_id(it.url, it.title),
                title=it.title,
                content=f"Comunicado de {it.spec.label}: {it.title}",
                url=it.url,
                author=it.spec.name,
                published=it.published.isoformat(),
                source=it.spec.label,
                source_type='regulator',
                tags=['regulador', it.spec.country],
                metadata={
                    'regulator': it.spec.name,
                    'country': it.spec.country,
                    'via': 'press_page' if it.spec.page else 'google_news',
                },
                keywords=self.extract_keywords(it.title),
            ))
        return items

    def _parse_date(self, date_struct) -> datetime:
        """Parse date from feedparser date structure."""
        if not date_struct:
            return datetime.now()

        try:
            # feedparser returns time.struct_time
            if hasattr(date_struct, 'tm_year'):
                return datetime(*date_struct[:6])

            # Try parsing string
            if isinstance(date_struct, str):
                return date_parser.parse(date_struct)

        except Exception as e:
            logger.warning(f"Failed to parse date: {e}")

        return datetime.now()

    def add_linked_article_urls(self, seen_urls: set):
        """
        Register URLs already collected from RSS to avoid duplicates.

        Args:
            seen_urls: Set of normalized URLs already collected.
        """
        self.link_follower.seen_urls.update(seen_urls)

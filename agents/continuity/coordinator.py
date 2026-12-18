"""
Continuity Coordinator

Orchestrates the two-stage continuity detection process:
  Stage A: Parallel story matching (4 matchers)
  Stage B: Editorial curation (1 curator)
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional

from ..llm_client import AsyncAnthropicClient
from ..base import CategoryReport, AnalyzedItem, StoryMatch, ContinuationInfo
from .matcher import StoryMatcher
from .curator import EditorialCurator

logger = logging.getLogger(__name__)



_CATEGORIAS_ES = {"news": "Noticias", "research": "Investigación", "social": "Redes", "reddit": "Reddit"}
_MESES_ES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
             "septiembre", "octubre", "noviembre", "diciembre")


def seguimiento_text(original_date: str, original_category: str, original_item_id: str) -> str:
    """"Seguimiento de [Noticias](enlace) del 23 de noviembre:" (vacío si falta la fecha)."""
    import re as _re
    m = _re.match(r"(\d{4})-(\d{2})-(\d{2})", str(original_date or ""))
    if not m or not 1 <= int(m.group(2)) <= 12:
        return ""
    cat = _CATEGORIAS_ES.get(str(original_category or "").lower(), "el radar")
    link = f"/?date={original_date}&category={original_category}#item-{original_item_id}"
    return f"Seguimiento de [{cat}]({link}) del {int(m.group(3))} de {_MESES_ES[int(m.group(2)) - 1]}:"


class ContinuityCoordinator:
    """
    Coordinates the two-stage continuity detection process.

    Flow:
    1. Load historical data from past N days
    2. Run 4 parallel matchers (Stage A) - one per category
    3. Aggregate all matches
    4. Run editorial curator (Stage B) - makes nuanced decisions
    5. Apply continuation info to items
    6. Filter demoted items from top_items
    """

    # Categories to process
    CATEGORIES = ['news', 'research', 'social', 'reddit']

    def __init__(
        self,
        async_client: AsyncAnthropicClient,
        web_dir: str,
        target_date: str,
        lookback_days: int = 2
    ):
        """
        Initialize continuity coordinator.

        Args:
            async_client: Async Anthropic client for LLM calls.
            web_dir: Directory containing web/data/{date} folders.
            target_date: Current report date (YYYY-MM-DD).
            lookback_days: Calendar window (days) in which to look for the last
                LOOKBACK_EDITIONS published editions.
        """
        self.async_client = async_client
        self.web_dir = web_dir
        self.target_date = target_date
        self.lookback_days = lookback_days
        self.data_dir = os.path.join(web_dir, 'data')

    async def process(
        self,
        category_reports: Dict[str, CategoryReport]
    ) -> Dict[str, CategoryReport]:
        """
        Full continuity detection pipeline.

        Args:
            category_reports: Dict mapping category to CategoryReport.

        Returns:
            Updated category_reports with continuation info applied.
        """
        logger.info(f"Continuity detection: looking back {self.lookback_days} days from {self.target_date}")

        # Step 1: Load historical data
        historical_items = self._load_historical_items()
        if not historical_items:
            logger.info("No historical data found, skipping continuity detection")
            return category_reports

        logger.info(f"Loaded {len(historical_items)} historical items")

        # Step 2: Stage A - Parallel matching
        logger.info("Stage A: Running parallel matchers...")
        all_matches = await self._run_matchers(category_reports, historical_items)

        if not all_matches:
            logger.info("No story matches found")
            return category_reports

        logger.info(f"Stage A complete: {len(all_matches)} matches found")

        # Fill in historical item details for matches
        historical_lookup = {item['id']: item for item in historical_items}
        for match in all_matches:
            hist_item = historical_lookup.get(match.historical_item_id, {})
            match.historical_category = hist_item.get('category', '')
            match.historical_date = hist_item.get('date', '')
            match.historical_title = hist_item.get('title', '')

        # Step 3: Stage B - Editorial curation
        logger.info("Stage B: Running editorial curator...")
        today_lookup = self._build_today_lookup(category_reports)
        continuations = await self._run_curator(all_matches, today_lookup, historical_lookup)

        if not continuations:
            logger.info("No continuation decisions made")
            return category_reports

        logger.info(f"Stage B complete: {len(continuations)} decisions made")

        # Step 4: Apply continuations to items
        category_reports = self._apply_continuations(category_reports, continuations)

        # Step 5: Filter demoted items from top_items
        category_reports = self._filter_demoted_items(category_reports)

        return category_reports

    # 30 nov: con ediciones L-M-V, mirar "2 días de calendario" dejaba el lunes sin
    # historial (sábado y domingo no tienen edición) y cuatro historias del viernes
    # salieron como novedad. Ahora se miran las últimas N ediciones publicadas.
    LOOKBACK_EDITIONS = 3

    def _previous_editions(self) -> List[str]:
        """Fechas de las últimas ediciones publicadas antes de la fecha objetivo, dentro
        de una ventana de `lookback_days` días de calendario."""
        target_dt = datetime.strptime(self.target_date, '%Y-%m-%d')
        try:
            names = os.listdir(self.data_dir)
        except OSError:
            return []
        dates = []
        for name in names:
            try:
                dt = datetime.strptime(name, '%Y-%m-%d')
            except ValueError:
                continue
            if dt < target_dt and (target_dt - dt).days <= self.lookback_days:
                dates.append(name)
        return sorted(dates)[-self.LOOKBACK_EDITIONS:][::-1]

    def _load_historical_items(self) -> List[Dict[str, Any]]:
        """
        Load historical items from the previous published editions.

        Returns:
            List of historical item dicts with id, title, summary, category, date.
        """
        items = []
        for date_str in self._previous_editions():
            date_dir = os.path.join(self.data_dir, date_str)
            nota_ids = set()
            try:
                with open(os.path.join(date_dir, 'summary.json'), 'r', encoding='utf-8') as f:
                    edition = (json.load(f).get('edition') or {})
                nota_ids = {str(n.get('item_id')) for n in edition.get('notas') or [] if n.get('item_id')}
            except Exception:
                pass

            for category in self.CATEGORIES:
                category_file = os.path.join(date_dir, f'{category}.json')
                if not os.path.exists(category_file):
                    continue

                try:
                    with open(category_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)

                    category_items = data.get('items', [])

                    # Top items (to reduce context size) plus every item that was a note.
                    for pos, item in enumerate(category_items):
                        if pos >= 15 and str(item.get('id', '')) not in nota_ids:
                            continue
                        items.append({
                            'id': item.get('id', ''),
                            'date': date_str,
                            'category': category,
                            'title': item.get('title', ''),
                            'summary': item.get('summary', ''),
                            'source': item.get('source', ''),
                            'url': item.get('url', '')
                        })

                except Exception as e:
                    logger.warning(f"Failed to load {category_file}: {e}")
                    continue

        return items

    async def _run_matchers(
        self,
        category_reports: Dict[str, CategoryReport],
        historical_items: List[Dict[str, Any]]
    ) -> List[StoryMatch]:
        """
        Run all category matchers in parallel.

        Returns:
            Aggregated list of matches from all matchers.
        """
        # Create matchers for each category
        matchers = {
            cat: StoryMatcher(self.async_client, cat)
            for cat in self.CATEGORIES
        }

        # Create matching tasks
        async def match_category(category: str) -> List[StoryMatch]:
            if category not in category_reports:
                return []

            report = category_reports[category]
            # Match top 15 items per category
            items_to_match = report.top_items[:15]

            if not items_to_match:
                return []

            matcher = matchers[category]
            return await matcher.find_matches(items_to_match, historical_items)

        # Run all matchers in parallel
        tasks = [match_category(cat) for cat in self.CATEGORIES]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Aggregate results
        all_matches = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                logger.error(f"Matcher for {self.CATEGORIES[i]} failed: {result}")
                continue
            all_matches.extend(result)

        return all_matches

    async def _run_curator(
        self,
        matches: List[StoryMatch],
        today_lookup: Dict[str, AnalyzedItem],
        historical_lookup: Dict[str, Dict[str, Any]]
    ) -> List[ContinuationInfo]:
        """
        Run the editorial curator on matched pairs.

        Returns:
            List of ContinuationInfo decisions.
        """
        curator = EditorialCurator(self.async_client)
        return await curator.curate(matches, today_lookup, historical_lookup)

    def _build_today_lookup(
        self,
        category_reports: Dict[str, CategoryReport]
    ) -> Dict[str, AnalyzedItem]:
        """Build lookup of all today's items by ID."""
        lookup = {}
        for category, report in category_reports.items():
            for item in report.all_items:
                lookup[item.item.id] = item
        return lookup

    def _apply_continuations(
        self,
        category_reports: Dict[str, CategoryReport],
        continuations: List[ContinuationInfo]
    ) -> Dict[str, CategoryReport]:
        """
        Apply continuation info to matching items.

        Also prepends reference text to item summaries.
        """
        # Build lookup of continuations by today's item ID
        cont_lookup = {}
        for cont in continuations:
            today_id = getattr(cont, '_today_item_id', None)
            if today_id:
                cont_lookup[today_id] = cont

        if not cont_lookup:
            return category_reports

        # Apply to items in all categories
        for category, report in category_reports.items():
            for item in report.all_items:
                if item.item.id in cont_lookup:
                    cont = cont_lookup[item.item.id]
                    item.continuation = cont

                    # 25 nov: el aviso de seguimiento se arma aquí, en español y con la
                    # fecha real. El curador (heredado) proponía frases en inglés con
                    # "yesterday" aunque la edición anterior fuera de dos días antes.
                    ref_text = seguimiento_text(cont.original_date, cont.original_category,
                                                cont.original_item_id)
                    if ref_text:
                        cont.reference_text = ref_text
                    if ref_text and not item.summary.startswith("Seguimiento de "):
                        item.summary = f"{ref_text} {item.summary}"

            # Also update top_items references
            for item in report.top_items:
                if item.item.id in cont_lookup:
                    cont = cont_lookup[item.item.id]
                    item.continuation = cont

        return category_reports

    # When the curator marks a continuation as should_demote, lower the
    # importance score so downstream consumers (cross-category topic
    # detection, executive summary, hero image, etc.) all see the demoted
    # ranking — not just top_items membership.
    DEMOTED_SCORE_CAP = 59  # keep below the 60 "noteworthy" threshold

    def _filter_demoted_items(
        self,
        category_reports: Dict[str, CategoryReport]
    ) -> Dict[str, CategoryReport]:
        """
        Demote continuation items in two ways:
          1. Lower their importance_score across all_items AND top_items so
             downstream phases (topic detection, hero, exec summary) see the
             demoted ranking.
          2. Filter them out of top_items, backfilling from non-demoted items.

        Filtering alone isn't enough because backfill can re-introduce a
        demoted item, and other phases read all_items / top_items by score.
        """
        for category, report in category_reports.items():
            # Step 1: lower scores in place across the full population so
            # backfilled items and downstream consumers see the new ranking.
            seen_ids = set()
            for item in list(report.all_items) + list(report.top_items):
                if item.item.id in seen_ids:
                    continue
                seen_ids.add(item.item.id)
                if item.continuation and item.continuation.should_demote:
                    # 18 dic: una repetición que el curador baja (Banco do Brasil, nota
                    # del 16 dic) tampoco va a los temas ni al resumen ejecutivo como si
                    # fuera nueva.
                    if str(getattr(item.continuation, "continuation_type", "")) == "rehash":
                        meta = item.item.metadata if isinstance(item.item.metadata, dict) else {}
                        fresh = dict(meta.get("freshness") or {}) if isinstance(meta.get("freshness"), dict) else {}
                        fresh["exclude_from_summaries"] = True
                        meta["freshness"] = fresh
                        item.item.metadata = meta
                    original = item.importance_score
                    if original > self.DEMOTED_SCORE_CAP:
                        item.importance_score = min(
                            self.DEMOTED_SCORE_CAP,
                            int(original * 0.5)
                        )
                        logger.debug(
                            f"{category}: Demoted '{item.item.title[:60]}' "
                            f"score {original} -> {item.importance_score}"
                        )

            # Step 2: filter demoted items out of top_items, with backfill.
            original_top = report.top_items
            filtered_top = [
                item for item in original_top
                if not (item.continuation and item.continuation.should_demote)
            ]

            demoted_count = len(original_top) - len(filtered_top)
            if demoted_count > 0:
                logger.info(f"{category}: Demoted {demoted_count} items from top stories")

                # Backfill if needed
                if len(filtered_top) < 10:
                    # Get items not already in filtered_top, sorted by the
                    # (now-updated) importance score so backfill picks the
                    # genuinely strongest replacements.
                    filtered_ids = {item.item.id for item in filtered_top}
                    remaining = sorted(
                        (
                            item for item in report.all_items
                            if item.item.id not in filtered_ids
                            and not (item.continuation and item.continuation.should_demote)
                        ),
                        key=lambda i: i.importance_score,
                        reverse=True,
                    )
                    needed = 10 - len(filtered_top)
                    filtered_top.extend(remaining[:needed])

                # Re-sort top_items by the (possibly-updated) score so demoted
                # items that survived (because there were no replacements) sink
                # to the bottom of the list rather than staying in #1.
                filtered_top.sort(key=lambda i: i.importance_score, reverse=True)
                report.top_items = filtered_top

        return category_reports

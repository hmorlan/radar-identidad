<script lang="ts">
	import { page } from '$app/stores';
	import { browser } from '$app/environment';
	import { goto, afterNavigate } from '$app/navigation';
	import { tick } from 'svelte';
	import { get } from 'svelte/store';
	import { currentDate, availableDates, isLoading as storeLoading, resolveLatestDate } from '$lib/stores/dateStore';
	import { loadDaySummary, loadCategoryData, preloadAdjacentDates, getAvailableDates } from '$lib/services/dataLoader';
	import { parseDate, formatDate } from '$lib/services/dateUtils';
	import type { DaySummary, CategoryData, Category } from '$lib/types';
	import { CATEGORY_CONFIG } from '$lib/types';
	import DateNavigator from '$lib/components/calendar/DateNavigator.svelte';
	import HeroSection from '$lib/components/layout/HeroSection.svelte';
	import TopicCard from '$lib/components/news/TopicCard.svelte';
	import NewsList from '$lib/components/news/NewsList.svelte';
	import LinkPreview from '$lib/components/news/LinkPreview.svelte';
	import { registerItems } from '$lib/services/itemIndex';
	import LoadingSpinner from '$lib/components/common/LoadingSpinner.svelte';
	import ErrorMessage from '$lib/components/common/ErrorMessage.svelte';
	import EmptyState from '$lib/components/common/EmptyState.svelte';
	import ComingSoon from '$lib/components/common/ComingSoon.svelte';
	import EditionView from '$lib/components/edition/EditionView.svelte';
	import { safeHtml } from '$lib/services/safeHtml';
	import { hasReplayData } from '$lib/services/replayLoader';
	import { dataUrl } from '$lib/services/dataBase';

	// Data state
	let summary: DaySummary | null = null;
	let categoryData: CategoryData | null = null;
	let dataLoading = false;
	let error: string | null = null;
	// Fecha pedida que no tiene edición (no es error: las ediciones salen L-M-V).
	let missingDate: string | null = null;
	let activeLoadId = 0;
	let lastHandledRouteKey = '';

	const validCategories: Category[] = ['news', 'research', 'social', 'reddit'];
	// Categorías visibles en el radar (Reddit está desactivado).
	const navCategories: Category[] = ['news', 'research', 'social'];

	// Read query params
	$: dateParam = $page.url.searchParams.get('date');
	$: rawCategoryParam = $page.url.searchParams.get('category');
	$: categoryParam =
		rawCategoryParam && validCategories.includes(rawCategoryParam as Category)
			? (rawCategoryParam as Category)
			: null;
	$: hasExplicitDate = dateParam !== null;
	$: routeKey = `${dateParam ?? 'latest'}|${rawCategoryParam ?? ''}`;

	// Validate params
	$: isValidDate = !hasExplicitDate || parseDate(dateParam ?? '') !== null;
	$: effectiveDate = hasExplicitDate ? (isValidDate ? dateParam : null) : ($currentDate || null);
	$: overviewHref = hasExplicitDate && effectiveDate ? `/?date=${effectiveDate}` : '/';
	$: categoryHref = (category: Category) =>
		hasExplicitDate && effectiveDate
			? `/?date=${effectiveDate}&category=${category}`
			: `/?category=${category}`;

	$: if (!$storeLoading && routeKey !== lastHandledRouteKey) {
		lastHandledRouteKey = routeKey;
		void handleRouteChange(dateParam, rawCategoryParam);
	}

	// Surface the replay CTA only for dates that actually have a replay index —
	// most historical dates predate the recorder, and a dead link is worse than none.
	let replayUrl: string | null = null;
	$: {
		const forDate = effectiveDate;
		replayUrl = null;
		if (forDate) {
			void hasReplayData(forDate).then((exists) => {
				// Ignore a probe that resolved after the user moved to another date.
				if (exists && forDate === effectiveDate) replayUrl = `/replay?date=${forDate}`;
			});
		}
	}

	// Ediciones vecinas de una fecha sin edición (las fechas vienen de la más nueva a la más vieja).
	$: previousEdition = missingDate ? ($availableDates.find((d) => d < (missingDate ?? '')) ?? null) : null;
	$: nextEdition = missingDate
		? ([...$availableDates].reverse().find((d) => d > (missingDate ?? '')) ?? null)
		: null;
	$: editionHref = (d: string) => (categoryParam ? `/?date=${d}&category=${categoryParam}` : `/?date=${d}`);

	// Show loading when store is initializing OR when data is loading
	$: loading = $storeLoading || dataLoading;

	// No published editions yet: show the coming-soon landing instead of an empty report.
	$: showComingSoon = !$storeLoading && !hasExplicitDate && !categoryParam && $availableDates.length === 0;

	// Get category config for category view
	$: config = categoryParam ? CATEGORY_CONFIG[categoryParam] : null;

	// Scroll to the hash target once it exists. The target card isn't in the DOM
	// until the route's data fetch resolves and the list renders, so a fixed delay
	// can't work — retry per frame (bounded) until the element appears, then jump
	// instantly: a smooth animation over a 300+ card page gets cancelled by
	// Firefox when late content reflows mid-scroll.
	let scrollAttemptToken = 0; // bumping cancels any in-flight retry loop
	let userScrolledDuringNav = false; // once the user scrolls, stop chasing the anchor until the next navigation

	function scrollToHashTarget(hash: string): void {
		if (!browser || !hash || userScrolledDuringNav) return;
		const id = decodeURIComponent(hash.slice(1));
		const token = ++scrollAttemptToken;
		let framesLeft = 120; // ~2s at 60fps

		const cancel = () => {
			if (token === scrollAttemptToken) scrollAttemptToken++;
			userScrolledDuringNav = true;
			cleanup();
		};
		const cleanup = () => {
			window.removeEventListener('wheel', cancel);
			window.removeEventListener('touchstart', cancel);
		};
		window.addEventListener('wheel', cancel, { passive: true });
		window.addEventListener('touchstart', cancel, { passive: true });

		const attempt = () => {
			if (token !== scrollAttemptToken) {
				cleanup();
				return;
			}
			const el = document.getElementById(id);
			if (el) {
				requestAnimationFrame(() => {
					cleanup();
					if (token !== scrollAttemptToken) return;
					el.scrollIntoView({ behavior: 'instant', block: 'start' });
				});
				return;
			}
			if (--framesLeft > 0) requestAnimationFrame(attempt);
			else cleanup();
		};
		requestAnimationFrame(attempt);
	}

	afterNavigate((nav) => {
		if (nav.type === 'popstate') return; // let SvelteKit restore scroll on back/forward
		userScrolledDuringNav = false;
		const to = nav.to?.url;
		if (!to?.hash) {
			scrollAttemptToken++;
			return;
		}
		if (nav.from && nav.from.url.pathname === to.pathname && nav.from.url.search === to.search) {
			return; // hash-only navigation: the browser-native path already scrolls
		}
		scrollToHashTarget(to.hash);
	});

	async function handleRouteChange(rawDate: string | null, rawCategory: string | null) {
		if (rawCategory && !validCategories.includes(rawCategory as Category)) {
			const fallbackUrl = rawDate && parseDate(rawDate) ? `/?date=${rawDate}` : '/';
			goto(fallbackUrl, { replaceState: true });
			return;
		}

		if (rawDate && parseDate(rawDate) === null) {
			const fallbackUrl = rawCategory ? `/?category=${rawCategory}` : '/';
			goto(fallbackUrl, { replaceState: true });
			return;
		}

		const loadId = ++activeLoadId;
		error = null;

		const resolvedCategory = rawCategory as Category | null;
		const resolvedDate = rawDate ?? (await resolveLatestDate(true));
		if (loadId !== activeLoadId) {
			return;
		}

		if (!resolvedDate) {
			summary = null;
			categoryData = null;
			error = 'Todavía no hay ediciones.';
			return;
		}

		currentDate.set(resolvedDate);
		// El índice puede no haber llegado aún al store (la página corre antes que
		// el onMount del layout); loadIndex está en caché, así que no cuesta otra petición.
		let dates = get(availableDates);
		if (rawDate && !dates.length) dates = await getAvailableDates();
		if (loadId !== activeLoadId) return;
		if (rawDate && dates.length && !dates.includes(rawDate)) {
			// Sin edición ese día: aviso y enlaces, sin pedir archivos que no existen.
			missingDate = rawDate;
			summary = null;
			categoryData = null;
			error = null;
			return;
		}
		missingDate = null;
		await loadRouteData(resolvedDate, resolvedCategory, loadId);
	}

	// Feed the link-preview index from data we already hold. Every category's
	// top_items ships inside summary.json, which covers most of the internal links
	// the enricher writes — those previews then need no fetch of their own.
	function indexItems(date: string, day: DaySummary, cat: CategoryData | null) {
		for (const entry of Object.values(day.categories ?? {})) {
			registerItems(date, entry?.top_items);
		}
		if (cat) registerItems(date, cat.items);
	}

	async function loadRouteData(date: string, category: Category | null, loadId: number) {
		dataLoading = true;
		error = null;
		summary = null;
		categoryData = null;

		try {
			if (category) {
				const [summaryData, catData] = await Promise.all([
					loadDaySummary(date),
					loadCategoryData(date, category)
				]);

				if (loadId !== activeLoadId) {
					return;
				}

				summary = summaryData;
				categoryData = catData;
				indexItems(date, summaryData, catData);
			} else {
				const summaryData = await loadDaySummary(date);
				if (loadId !== activeLoadId) {
					return;
				}

				summary = summaryData;
				indexItems(date, summaryData, null);
				preloadAdjacentDates(date);
			}
		} catch (e) {
			if (loadId !== activeLoadId) {
				return;
			}

			// El mensaje técnico (p. ej. "Failed to fetch") va a la consola, no al lector.
			console.error('Carga de la edición', e);
			error = 'Revisa tu conexión e inténtalo de nuevo. Si el problema sigue, vuelve a la edición más reciente.';
			summary = null;
			categoryData = null;
		} finally {
			if (loadId === activeLoadId) {
				dataLoading = false;
				if (!error) {
					await tick();
					scrollToHashTarget($page.url.hash);
				}
			}
		}
	}

	function retry() {
		lastHandledRouteKey = '';
		void handleRouteChange(dateParam, rawCategoryParam);
	}

	// Format executive summary for display
	function formatExecutiveSummary(text: string, html?: string): string {
		if (html) {
			return html;
		}
		let formatted = text.replace(/^##\s*Resumen de la edición[^\n]*\n+/i, '');
		formatted = formatted.split(/\n\n+/).map(p => `<p class="mb-4 last:mb-0">${p.trim()}</p>`).join('');
		return formatted;
	}
</script>

<svelte:head>
	{#if categoryParam && config}
		<title>{config.title} - {effectiveDate || 'Última edición'} | Radar de Identidad</title>
	{:else}
		<title>Radar de Identidad</title>
	{/if}
</svelte:head>

<!-- Previews for the enricher's internal links. Listens at the document level,
     so mounting it here scopes it to this route. -->
<LinkPreview fallbackDate={effectiveDate} />

{#if !showComingSoon && !categoryParam && !loading && !error && summary}
	<EditionView
		{summary}
		heroImageUrl={summary.hero_image_url ? dataUrl(summary.hero_image_url) : null}
		{categoryHref}
		validCategories={navCategories}
		executiveSummaryHtml={formatExecutiveSummary(summary.executive_summary, summary.executive_summary_html)}
	/>
{:else}
<div class="max-w-7xl mx-auto px-4 sm:px-10 py-8">
	{#if showComingSoon}
		<ComingSoon />
	{:else}
	{#if categoryParam && config}
		<!-- Category View Header -->
		<div class="mb-8 pb-6 border-b border-line">
			<a href={overviewHref} class="t-meta text-electric hover:underline">&larr; Volver a la edición</a>
			<h1 class="t-display-hero text-ink mt-3">{config.title}</h1>
			{#if categoryData}
				<p class="t-meta text-ink-muted mt-2">{categoryData.total_items} notas analizadas · {effectiveDate ? formatDate(effectiveDate) : ''}</p>
			{/if}
		</div>
	{/if}

	<!-- Date Navigator with coverage info -->
	<div class="mb-8">
		<DateNavigator coverageDate={summary?.coverage_date} />
	</div>

	{#if loading}
		<div class="py-20">
			<LoadingSpinner size="lg" />
		</div>
	{:else if missingDate}
		<div class="sin-edicion text-center py-12">
			<p class="t-kicker text-oro">Sin edición</p>
			<p class="t-display-hero text-tinta mt-3">No hay edición para esta fecha</p>
			<p class="text-tinta-suave mt-3">El radar se publica lunes, miércoles y viernes.</p>
			<p class="mt-6 flex flex-wrap justify-center gap-x-6 gap-y-2 t-ui">
				{#if previousEdition}
					<a class="text-oro hover:underline" href={editionHref(previousEdition)}>&larr; Edición anterior</a>
				{/if}
				{#if nextEdition}
					<a class="text-oro hover:underline" href={editionHref(nextEdition)}>Edición siguiente &rarr;</a>
				{/if}
				<a class="text-oro hover:underline" href="/archive">Archivo</a>
			</p>
		</div>
	{:else if error}
		<ErrorMessage title="No se pudo cargar la edición" message={error} onRetry={retry} />
	{:else if categoryParam && categoryData}
		<!-- Category View -->
		<!-- Notice Banner (e.g., weekend arXiv notice) -->
		{#if categoryData.notice}
			<div
				class="mb-6 p-4 rounded-lg border-l-4 {categoryData.notice.type === 'info'
					? 'bg-caja border-oro text-tinta'
					: 'bg-caja border-terracota text-tinta'}"
			>
				<div class="flex items-start gap-3">
					<svg
						class="w-5 h-5 flex-shrink-0 mt-0.5"
						fill="currentColor"
						viewBox="0 0 20 20"
					>
						<path
							fill-rule="evenodd"
							d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-7-4a1 1 0 11-2 0 1 1 0 012 0zM9 9a1 1 0 000 2v3a1 1 0 001 1h1a1 1 0 100-2v-3a1 1 0 00-1-1H9z"
							clip-rule="evenodd"
						/>
					</svg>
					<div>
						<p class="font-semibold">{categoryData.notice.title}</p>
						<p class="mt-1 text-sm opacity-90">{categoryData.notice.message}</p>
					</div>
				</div>
			</div>
		{/if}

		{#if categoryData.items.length === 0}
			<EmptyState
				title="Sin notas en esta categoría"
				message="No hay notas en esta categoría para {effectiveDate}."
			/>
		{:else}
			<!-- Category Summary -->
			{#if categoryData.category_summary}
				<section class="mb-8">
					<div class="card border-l-4" style="border-left-color: {config?.color}">
						<h2 class="font-semibold text-radar-gray-800 dark:text-radar-gray-100 mb-3">
							Resumen: {config?.title}
						</h2>
						<div class="prose-summary max-w-none">
							{@html safeHtml(categoryData.category_summary_html || categoryData.category_summary)}
						</div>
					</div>
				</section>
			{/if}

			<!-- Themes -->
			{#if categoryData.themes && categoryData.themes.length > 0}
				<section class="mb-8">
					<h2 class="font-semibold text-radar-gray-800 dark:text-radar-gray-100 mb-4">
						Temas
					</h2>
					<div class="flex flex-wrap gap-2">
						{#each categoryData.themes as theme}
							<span
								class="px-3 py-1.5 rounded-full text-sm font-medium text-radar-gray-800 dark:text-radar-gray-100 border"
								style="background-color: {config?.color}26; border-color: {config?.color}66"
							>
								{theme.name} ({theme.item_count})
							</span>
						{/each}
					</div>
				</section>
			{/if}

			<!-- All Items -->
			<section>
				<h2 class="font-semibold text-radar-gray-800 dark:text-radar-gray-100 mb-6">
					Todas las notas ({categoryData.items.length})
				</h2>
				<NewsList items={categoryData.items} category={categoryParam} date={effectiveDate || ''} />
			</section>
		{/if}
	{:else if summary}
		<!-- Overview View -->
		<!-- Hero Section -->
		<section class="mb-8">
			<HeroSection
				date={summary.date}
				coverageDate={summary.coverage_date}
				totalItems={summary.total_items_analyzed}
				heroImageUrl={summary.hero_image_url ? dataUrl(summary.hero_image_url) : null}
				collectionStatus={summary.collection_status?.overall || 'success'}
				modelDisplayName={summary.llm_model_display || summary.llm_model || null}
				imageModelDisplayName={summary.image_model_display || summary.image_model
					|| summary.hero_image_usage?.model || null}
				{replayUrl}
			/>
		</section>

		<!-- Resumen de la edición -->
		<section class="mb-12">
			<div class="card border-l-4 border-radar-accent dark:border-radar-accent">
				<div class="flex items-center justify-between mb-4">
					<h2 class="text-xl font-bold text-radar-gray-800 dark:text-radar-gray-100">
						Resumen de la edición
					</h2>
					<span class="text-sm text-radar-gray-500 dark:text-radar-gray-400">
						{summary.total_items_analyzed} notas analizadas
					</span>
				</div>
				<div class="prose-summary max-w-none">
					{@html safeHtml(formatExecutiveSummary(summary.executive_summary, summary.executive_summary_html))}
				</div>
			</div>
		</section>

		<!-- Top Topics -->
		{#if summary.top_topics && summary.top_topics.length > 0}
			<section class="mb-12">
				<h2 class="text-xl font-bold text-radar-gray-800 dark:text-radar-gray-100 mb-6">
					Temas
				</h2>
				<div class="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
					{#each summary.top_topics as topic}
						<TopicCard {topic} />
					{/each}
				</div>
			</section>
		{/if}

		<!-- Category Sections -->
		{#each validCategories as category}
			{@const catSummary = summary.categories[category]}
			{#if catSummary && catSummary.top_items.length > 0}
				<section class="mb-12">
					<div class="flex items-center justify-between mb-6">
						<div class="flex items-center gap-3">
							<span
								class="w-3 h-3 rounded-full"
								style="background-color: {CATEGORY_CONFIG[category].color}"
							></span>
							<h2 class="text-xl font-bold text-radar-gray-800 dark:text-radar-gray-100">
								{CATEGORY_CONFIG[category].title}
							</h2>
							<span class="text-sm text-radar-gray-500">
								({catSummary.count})
							</span>
						</div>
						<a
							href={categoryHref(category)}
							class="text-sm font-medium text-radar-accent hover:text-radar-accent-dark transition-colors"
						>
							Ver todo &rarr;
						</a>
					</div>

					<NewsList items={catSummary.top_items} {category} date={effectiveDate || ''} limit={5} totalCount={catSummary.count} />
				</section>
			{/if}
		{/each}
	{:else}
		<EmptyState
			title="Sin edición para esta fecha"
			message="No hay una edición publicada para la fecha seleccionada."
		/>
	{/if}
	{/if}
</div>
{/if}

<script lang="ts">
	import type { TopTopic, Category } from '$lib/types';
	import { CATEGORY_CONFIG } from '$lib/types';
	import { safeHtml } from '$lib/services/safeHtml';

	export let topic: TopTopic;

	$: categories = Object.entries(topic.category_breakdown || {})
		.filter(([_, count]) => count > 0)
		.map(([cat, count]) => [cat as Category, count] as [Category, number])
		.filter(([cat]) => CATEGORY_CONFIG[cat] !== undefined);
</script>

<div class="card">
	<h3 class="font-semibold text-lg text-radar-gray-800 dark:text-radar-gray-100 mb-2">
		{topic.name}
	</h3>

	<!-- Description (with HTML links if available) -->
	{#if topic.description_html}
		<div class="text-radar-gray-700 dark:text-radar-gray-300 leading-relaxed mb-4 prose prose-sm dark:prose-invert max-w-none">
			{@html safeHtml(topic.description_html)}
		</div>
	{:else if topic.description}
		<p class="text-radar-gray-700 dark:text-radar-gray-300 leading-relaxed mb-4">
			{topic.description}
		</p>
	{/if}

	<!-- Category breakdown -->
	{#if categories.length > 0}
		<div class="flex flex-wrap items-center gap-2">
			{#each categories as [category, count]}
				{@const config = CATEGORY_CONFIG[category]}
				<span
					class="inline-flex items-center gap-1.5 text-xs px-2 py-1 rounded-full text-radar-gray-700 dark:text-radar-gray-100"
					style="background-color: {config.color}26"
				>
					<span
						class="w-2 h-2 rounded-full"
						style="background-color: {config.color}"
					></span>
					{count} {(count === 1 ? config.singularTitle : config.title).toLowerCase()}
				</span>
			{/each}
		</div>
	{/if}

	<!-- Importance indicator -->
	{#if topic.importance}
		<div class="mt-3 pt-3 border-t border-radar-gray-100 dark:border-radar-gray-700">
			<div class="flex items-center gap-2">
				<div class="flex-1 h-1.5 bg-radar-gray-100 dark:bg-radar-gray-700 rounded-full overflow-hidden">
					<div
						class="h-full bg-radar-accent rounded-full transition-all"
						style="width: {topic.importance}%"
					></div>
				</div>
				<span class="text-xs text-radar-gray-500 font-medium">
					{Math.round(topic.importance)}%
				</span>
			</div>
		</div>
	{/if}
</div>

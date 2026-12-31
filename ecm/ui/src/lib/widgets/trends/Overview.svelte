<script lang="ts">
	import uPlot from 'uplot';
	import { Slider } from '#lib/shared/ui/slider/index.js';
	import { day, isoDate, smooth, type Period, type Series } from '#lib/entities/trends/model.js';

	let {
		color,
		bounds,
		period = $bindable(),
		row,
		windowSize
	}: {
		color: string;
		bounds: Period;
		period: Period;
		row: Series;
		windowSize: number;
	} = $props();
	let canvas: HTMLDivElement;
	let width = $state(0);
	const start = $derived(bounds[0]);
	const end = $derived(bounds[1]);
	$effect(() => {
		if (!width) return;
		const chart = new uPlot(
			{
				width,
				height: 22,
				padding: [1, 0, 1, 0],
				cursor: { show: false },
				legend: { show: false },
				axes: [{ show: false }, { show: false }],
				scales: { x: { time: false, range: [start * day, (end + 1) * day] } },
				series: [{}, { stroke: color, width: 0.9, points: { show: false } }]
			},
			[row.times, smooth(row.readings, windowSize)],
			canvas
		);
		return () => chart.destroy();
	});
	const fraction = (n: number) => ((n - start) / Math.max(1, end - start)) * 100 + '%';
	function move(e: PointerEvent & { currentTarget: HTMLDivElement }) {
		const el = e.currentTarget;
		const [a, b] = period;
		el.setPointerCapture(e.pointerId);
		el.onpointermove = (ev) => {
			const shift = Math.round(((ev.clientX - e.clientX) / width) * (end - start));
			const offset = Math.min(end - b, Math.max(start - a, shift));
			period = [a + offset, b + offset];
		};
		el.onlostpointercapture = () => (el.onpointermove = null);
	}
</script>

<div class="overview relative mr-11 rounded-sm border bg-sidebar">
	<div bind:this={canvas} bind:clientWidth={width}></div>
	{#if end > start}
		<Slider
			class="absolute inset-0"
			type="multiple"
			min={start}
			max={end}
			bind:value={period}
			thumbPositioning="exact"
			thumbLabels={['Начало периода', 'Конец периода']}
			formatValue={isoDate}
		/>
		<div
			class="absolute inset-y-0 cursor-grab touch-none bg-muted-foreground/20 active:cursor-grabbing"
			role="presentation"
			onpointerdown={move}
			style:left={fraction(period[0])}
			style:right={'calc(100% - ' + fraction(period[1]) + ')'}
		></div>
	{/if}
</div>

<style>
	.overview :global([data-slot='slider-track']) {
		display: none;
	}
	.overview :global([data-slot='slider-thumb']) {
		z-index: 1;
		width: 12px;
		height: 24px;
		border-radius: 4px;
		border-color: var(--muted-foreground);
		background: var(--background);
		cursor: ew-resize;
	}
	.overview :global([data-slot='slider-thumb'])::after {
		content: '';
		position: absolute;
		inset: 6px 3px;
		border-inline: 1px solid var(--muted-foreground);
	}
</style>

<script lang="ts">
	import uPlot from 'uplot';
	import 'uplot/dist/uPlot.min.css';
	import EventMarkers from './EventMarkers.svelte';
	import {
		colors, day, markerGroups, zoomPeriod, type Period, type Trends
	} from '#lib/entities/trends/model.js';

	let {
		data,
		engines,
		parameter,
		description,
		bounds,
		period = $bindable(),
		dark
	}: {
		data: Trends;
		engines: string[];
		parameter: string;
		description?: string | null;
		bounds: Period;
		period: Period;
		dark: boolean;
	} = $props();
	const title = $derived(parameter.replace('@', ' ') + (description ? ' - ' + description : ''));
	function lowerBound(values: Float64Array, value: number) {
		let lo = 0;
		let hi = values.length;
		while (lo < hi) {
			const mid = (lo + hi) >>> 1;
			if (values[mid] < value) lo = mid + 1;
			else hi = mid;
		}
		return lo;
	}

	const min = $derived(period[0] * day);
	const max = $derived((period[1] + 1) * day);
	const rows = $derived(data.series.filter((r) => r.parameter === parameter).map((r) => {
		const a = lowerBound(r.times, min);
		const b = lowerBound(r.times, max);
		return {
			engine: r.engine,
			times: r.times.subarray(a, b),
			readings: r.readings.subarray(a, b),
			means: r.means.subarray(a, b)
		};
	}));
	// Keep the same canvas when engines change. Unused series share empty buffers.
	const blank = new Float64Array();
	function facets(visible: typeof rows) {
		const pairs = palette.flatMap((_, i) => {
			const row = visible[i];
			const times = row?.times ?? blank;
			return [[times, row?.readings ?? blank], [times, row?.means ?? blank]];
		});
		// uPlot types cover aligned data only. Mode 2 takes [x, y] pairs.
		return [null, ...pairs] as unknown as uPlot.AlignedData;
	}
	const dates = new Intl.DateTimeFormat('ru', { day: 'numeric', month: 'short', timeZone: 'UTC' });
	const timestamp = new Intl.DateTimeFormat('ru', {
		dateStyle: 'short',
		timeStyle: 'short',
		timeZone: 'UTC'
	});
	let container: HTMLDivElement;
	let width = $state(0);
	let height = $state(0);
	let plot = $state.raw<uPlot>();
	let hover = $state('');
	const palette = $derived(colors(dark));
	let point = $state.raw<{ x: number; y: number; value: number; raw: boolean; color: string }>();

	function cursorMoved(u: uPlot) {
		const { event, left, top } = u.cursor;
		point = undefined;
		hover = '';
		if (left == null || top == null || left < 0) return;
		const time = u.posToVal(left, 'x');
		const radius = 8;
		let best = radius ** 2;
		let nearest = Infinity;
		const parts: string[] = [];
		for (const [k, row] of rows.entries()) {
			const { times, means, readings } = row;
			if (!times.length) continue;
			const i = lowerBound(times, time);
			const previous = i > 0 && (i === times.length || time - times[i - 1] < times[i] - time);
			const idx = previous ? i - 1 : i;
			const t = times[idx];
			if (Math.abs(t - time) < Math.abs(nearest - time)) {
				nearest = t;
				parts.length = 0;
			}
			if (t === nearest) parts.push(row.engine + ' — ' + means[idx].toFixed(2));

			// Synced charts receive cursor coordinates without a local mouse event.
			if (!event || event.buttons) continue;
			const last = u.posToVal(left + radius, 'x');
			for (let j = lowerBound(times, u.posToVal(left - radius, 'x')); times[j] <= last; j++) {
				const x = u.valToPos(times[j], 'x');
				for (const values of [readings, means]) {
					const value = values[j];
					const y = u.valToPos(value, 'y');
					const distance = (x - left) ** 2 + (y - top) ** 2;
					if (distance <= best) {
						best = distance;
						point = { x, y, value, raw: values === readings, color: palette[k] };
					}
				}
			}
		}
		if (parts.length) hover = [timestamp.format(nearest * 1000), ...parts].join('   ');
	}

	const empty = $derived(!rows.some((r) => r.times.length));
	let plotWidth = $state(0);
	const markers = $derived(markerGroups(data.events, min, max, plotWidth, engines.length > 1));
	const ataRows = $derived(Math.min(4, Math.max(0, ...markers.maintenance.map((g) => g.labels.length))));

	$effect(() => {
		const stroke = dark ? '#aaa' : '#737373';
		const grid = dark ? '#272727' : '#e5e5e5';
		const font = '12px ' + getComputedStyle(container).fontFamily;
		const series: uPlot.Series[] = [{}];
		for (const color of palette) {
			series.push(
				{
					fill: color + '50',
					paths: uPlot.paths.points!(),
					points: { show: false, size: 5, width: 0 }
				},
				{ stroke: color, width: 1.55, points: { show: false }, spanGaps: true }
			);
		}
		const chart = new uPlot(
			{
				mode: 2,
				width: container.clientWidth,
				height: container.clientHeight,
				padding: [18, 0, 0, 0],
				legend: { show: false },
				series,
				tzDate: (t) => uPlot.tzDate(new Date(t * 1000), 'UTC'),
				axes: [
					{
						font,
						stroke,
						grid: { show: false },
						border: { show: true, stroke: '#a3a3a3' },
						ticks: { size: 5, stroke: '#a3a3a3' },
						size: 35,
						gap: 9,
						space: 90,
						values: (u, ticks) =>
							ticks.map((t) =>
								u.valToPos(t, 'x') < 25
									? ''
									: max - min <= 2 * day
										? new Date(t * 1000).toISOString().slice(11, 16)
										: max - min > 365 * day
											? new Date(t * 1000).toISOString().slice(0, 7)
											: dates.format(t * 1000)
							)
					},
					{
						font,
						stroke,
						side: 1,
						size: 44,
						gap: 10,
						space: 45,
						ticks: { show: false },
						grid: { stroke: grid, width: 1 }
					}
				],
				cursor: {
					dataIdx: () => null,
					drag: { x: true, y: false, setScale: false },
					bind: {
						dblclick: () => () => {
							period = [...bounds];
							return null;
						}
					},
					sync: { key: 'trends' },
					y: false,
					points: { show: false }
				},
				hooks: {
					setSelect: [
						(u) => {
							const { left, width } = u.select;
							if (width > 4) {
								period = zoomPeriod(period, u.posToVal(left, 'x'), u.posToVal(left + width, 'x'));
							}
							u.setSelect({ left: 0, top: 0, width: 0, height: 0 }, false);
						}
					],
					setCursor: [cursorMoved]
				}
			},
			facets([]),
			container
		);
		plot = chart;
		if (document.fonts.status === 'loading') {
			void document.fonts.ready.then(() => {
				if (chart.root.isConnected) chart.redraw();
			});
		}
		return () => chart.destroy();
	});
	$effect(() => {
		point = undefined;
		if (width && height) plot?.setSize({ width, height });
	});
	$effect(() => {
		point = undefined;
		hover = '';
		plot?.setData(facets(rows), false);
		plot?.setScale('x', { min, max: max - 0.001 });
	});
</script>

<section aria-label={title}>
	<div class="caption">
		<span>{title}</span>
		{#if hover}<output>{hover}</output>{/if}
	</div>
	<div
		class="chart"
		style:margin-top={Math.max(0, ataRows * 16 + markers.moveRows * markers.rowHeight - 16) + 'px'}
		bind:this={container}
		bind:clientWidth={width}
		bind:clientHeight={height}
	>
		{#if empty}<p>Нет данных за этот период</p>{/if}
		<div class="markers" bind:clientWidth={plotWidth}>
			<EventMarkers {markers} {ataRows} {engines} {palette} {timestamp} {min} {max} {plotWidth} />
			{#if point}
				<div
					class="absolute z-10 size-2 -translate-1/2 rounded-full ring-2 ring-background"
					style:left={point.x + 'px'}
					style:top={point.y + 'px'}
					style:background={point.color}
				></div>
				<div
					role="tooltip"
					class="absolute z-10 flex w-max -translate-x-1/2 items-center gap-1.5 rounded-md bg-popover px-2 py-1 text-xs text-popover-foreground shadow-md ring-1 ring-foreground/10"
					style:left={'clamp(4.5rem, ' + point.x + 'px, 100% - 4.5rem)'}
					style:top={point.y + 'px'}
					style:transform={point.y < 24 ? 'translateY(12px)' : 'translateY(calc(-100% - 12px))'}
				>
					<span class="size-2 rounded-full" style:background={point.color}></span>
					<span>{point.raw ? 'Raw' : 'Smoothed'}: <strong>{point.value.toFixed(2)}</strong></span>
				</div>
			{/if}
		</div>
	</div>
</section>

<style>
	section {
		border-bottom: 1px solid var(--border);
		padding-top: 10px;
	}
	.caption {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		line-height: 20px;
		font-size: 13px;
		color: var(--muted-foreground);
		margin-bottom: 6px;
	}
	output {
		color: var(--foreground);
		font-variant-numeric: tabular-nums;
		white-space: pre-wrap;
	}
	.chart {
		position: relative;
		height: clamp(310px, 50vh, 520px);
	}
	:global(.dark) .chart :global(.u-select) {
		background-color: rgb(255 255 255 / 16%);
	}
	.markers {
		position: absolute;
		inset: 18px 44px 35px 0;
		pointer-events: none;
		container-type: size;
	}
	p {
		position: absolute;
		inset: 45% 0 auto;
		text-align: center;
		color: var(--muted-foreground);
	}
	@media (max-width: 640px) {
		.chart {
			height: 330px;
		}
		.caption {
			font-size: 12px;
		}
	}
</style>

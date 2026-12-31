<script lang="ts">
	import uPlot from 'uplot';
	import 'uplot/dist/uPlot.min.css';
	import { colors, day, smooth, zoomPeriod, type Period, type Trends } from '#lib/entities/trends/model.js';

	let {
		data,
		engines,
		parameter,
		description,
		bounds,
		period = $bindable(),
		windowSize,
		maintenance,
		dark
	}: {
		data: Trends;
		engines: string[];
		parameter: string;
		description?: string | null;
		bounds: Period;
		period: Period;
		windowSize: number;
		maintenance: boolean;
		dark: boolean;
	} = $props();
	const title = $derived(parameter.replace('@', ' ') + (description ? ' - ' + description : ''));
	const rows = $derived(
		engines.map((id) => data.series.find((s) => s.engine === id && s.parameter === parameter))
	);
	const aligned = $derived.by(() => {
		const tables = rows.map((r): uPlot.AlignedData =>
			r ? [r.times, r.readings, smooth(r.readings, windowSize)] : [[], [], []]
		);
		return uPlot.join(tables);
	});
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
	const min = $derived(period[0] * day);
	const max = $derived((period[1] + 1) * day);
	const empty = $derived(!rows.some((r) => r?.times.some((t) => t >= min && t < max)));
	function describe(e: Trends['events'][number]) {
		return [timestamp.format(e.time * 1000), e.engine, e.ata, e.reason].filter(Boolean).join(' — ');
	}
	const markers = $derived(maintenance ? data.events.filter((e) => e.time >= min && e.time < max) : []);

	$effect(() => {
		const palette = colors(dark);
		const stroke = dark ? '#aaa' : '#737373';
		const grid = dark ? '#272727' : '#e5e5e5';
		const font = '12px ' + getComputedStyle(container).fontFamily;
		const series: uPlot.Series[] = [{}];
		engines.forEach((id, i) => {
			const color = palette[i];
			series.push(
				{
					label: id,
					stroke: color,
					paths: () => null,
					points: { show: true, size: 3.5, width: 0, fill: color + '50' }
				},
				{ label: id, stroke: color, width: 1.55, points: { show: false }, spanGaps: true }
			);
		});
		const chart = new uPlot(
			{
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
					setCursor: [
						(u) => {
							const i = u.cursor.idx;
							if (i == null || (u.cursor.left ?? -1) < 0) {
								hover = '';
								return;
							}
							const parts = engines.flatMap((id, k) => {
								const v = u.data[2 * k + 1][i],
									avg = u.data[2 * k + 2][i];
								return v == null ? [] : [id + ' — ' + v.toFixed(2) + ' / ' + avg?.toFixed(2)];
							});
							hover = parts.length ? [timestamp.format(u.data[0][i] * 1000), ...parts].join('   ') : '';
						}
					]
				}
			},
			aligned,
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
		if (width && height) plot?.setSize({ width, height });
	});
	$effect(() => {
		plot?.setScale('x', { min, max: max - 0.001 });
	});
</script>

<section aria-label={title}>
	<div class="caption">
		<span>{title}</span>
		{#if hover}<output>{hover}</output>{/if}
	</div>
	<div class="chart" bind:this={container} bind:clientWidth={width} bind:clientHeight={height}>
		{#if empty}<p>Нет данных за этот период</p>{/if}
		<div class="markers">
			{#each markers as e, i (i)}
				<span
					role="img"
					aria-label={describe(e)}
					title={describe(e)}
					style:left={((e.time - min) / (max - min)) * 100 + '%'}
				></span>
			{/each}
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
	.markers {
		position: absolute;
		inset: 18px 44px 35px 0;
		pointer-events: none;
	}
	.markers span {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 4px;
		pointer-events: auto;
		border-left: 1px dashed #16a34a;
		cursor: help;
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

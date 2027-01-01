<script lang="ts">
	import * as Popover from '#lib/shared/ui/popover/index.js';
	import { ataGroup } from '#lib/entities/trends/ata.js';
	import { eventLabel, type markerGroups, type TrendEvent } from '#lib/entities/trends/model.js';

	let { markers, ataRows, engines, palette, timestamp, min, max, plotWidth }: {
		markers: ReturnType<typeof markerGroups>;
		ataRows: number;
		engines: string[];
		palette: string[];
		timestamp: Intl.DateTimeFormat;
		min: number;
		max: number;
		plotWidth: number;
	} = $props();

	const faded = 'opacity-70 group-hover:opacity-100 group-focus-visible:opacity-100';
	const moveColor = 'text-neutral-700 dark:text-neutral-300';

	function markerColor(event: TrendEvent) {
		return event.kind === 'maintenance' ? ataGroup(event.details).color : moveColor;
	}

	// One line per group and timestamp. Center simultaneous groups on their shared time.
	function lines(events: TrendEvent[]) {
		const times: { time: number; colors: string[] }[] = [];
		for (const event of events) {
			const last = times.at(-1);
			const color = markerColor(event);
			if (last?.time !== event.time) times.push({ time: event.time, colors: [color] });
			else if (!last.colors.includes(color)) last.colors.push(color);
		}
		return times;
	}
</script>

{#each [...markers.onwing, ...markers.maintenance] as group (group)}
	{const event = $derived(group.events[0])}
	{const ata = $derived(event.kind === 'maintenance')}
	{const offset = $derived(ata ? 0 : ataRows * 16 + (markers.moveRows - group.row - 1) * markers.rowHeight)}
	<Popover.Root>
		<Popover.Trigger
			openOnHover
			openDelay={120}
			aria-label={ata ? 'ТО, ATA ' + group.labels.map(eventLabel).join(', ') : event.engine + ' ' + eventLabel(event)}
			class="group pointer-events-auto absolute z-10 grid cursor-help rounded-sm bg-background text-[11px] leading-4 font-medium whitespace-nowrap tabular-nums hover:bg-accent"
			style="left: {group.left}px; width: {group.width}px; bottom: calc(100% + {offset}px)"
		>
			{#if ata}
				{#each group.labels.slice(0, 3) as e (e)}
					<span class={markerColor(e)}>{eventLabel(e)}</span>
				{/each}
				{#if group.labels.length > 3}<span>+{group.labels.length - 3}</span>{/if}
			{:else}
				<span class="flex flex-col {faded} {event.kind === 'removed' ? 'items-end' : 'items-start'}">
					{#if engines.length > 1}
						<span class="underline decoration-2 underline-offset-2" style:text-decoration-color={palette[engines.indexOf(event.engine)]}>{event.engine}</span>
					{/if}
					<span class={moveColor}>{eventLabel(event)}</span>
				</span>
			{/if}
			{#each lines(group.events) as line (line.time)}
				{#each line.colors as color, i (color)}
					<span
						class="absolute top-full -z-10 w-1.5 -translate-x-1/2 before:absolute before:inset-y-0 before:left-1/2 before:border-l before:border-dashed before:border-current group-hover:before:border-solid {color} {ata ? '' : faded}"
						data-line={ata ? 'ata' : group.clamped ? 'edge' : 'move'}
						style:--tick-height={markers.rowHeight - 7 + 'px'}
						style:height={'calc(100cqh + ' + offset + 'px)'}
						style:left={((line.time - min) / (max - min)) * plotWidth - group.left + (2 * i - line.colors.length + 1) + 'px'}
					></span>
				{/each}
			{/each}
		</Popover.Trigger>
		<Popover.Content
			side="top"
			collisionPadding={10}
			aria-label={ata ? 'Техническое обслуживание' : 'Снятие и установка двигателя'}
			class="max-h-[min(20rem,var(--bits-popover-content-available-height))] max-w-[calc(100vw-20px)] overflow-y-auto text-xs"
		>
			{#each group.events as e, i (i)}
				<div class="grid gap-1">
					<div class="flex items-center gap-1.5 font-medium">
						<span class="size-2 rounded-full" style:background={palette[engines.indexOf(e.engine)]}></span>
						Двигатель {e.engine}
						{#if e.kind === 'maintenance' && e.ata}<span class="ml-auto {markerColor(e)}">ATA {e.ata}</span>{/if}
					</div>
					{#if e.kind === 'maintenance'}
						<div>{e.details?.description ?? 'Без расшифровки'}</div>
						<div class={markerColor(e)}>{ataGroup(e.details).name}</div>
					{:else}
						<div class={moveColor}>
							{eventLabel(e)}{#if e.pos}, поз. {e.pos}{/if}
						</div>
					{/if}
					<time class="text-muted-foreground" datetime={new Date(e.time * 1000).toISOString()}>
						{timestamp.format(e.time * 1000)} UTC
					</time>
					{#if e.reason}<div class="wrap-anywhere">{e.reason}</div>{/if}
				</div>
			{/each}
		</Popover.Content>
	</Popover.Root>
{/each}

<style>
	[data-line='move']::after,
	[data-line='edge']::after {
		content: '';
		position: absolute;
		left: 2px;
		bottom: 100%;
		width: 2px;
		height: var(--tick-height);
		background: currentColor;
	}
	[data-line='edge']::after {
		bottom: auto;
		top: 0;
		height: 4px;
	}
</style>

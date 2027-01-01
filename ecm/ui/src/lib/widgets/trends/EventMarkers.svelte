<script lang="ts">
	import * as Popover from '#lib/shared/ui/popover/index.js';
	import { eventLabel, type markerGroups } from '#lib/entities/trends/model.js';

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
	const maintenanceColor = 'text-green-700 dark:text-green-400';
	const moveColor = 'text-neutral-700 dark:text-neutral-300';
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
					<span class={maintenanceColor}>{eventLabel(e)}</span>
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
			{#each group.events as e, i (i)}
				{#if !i || group.events[i - 1].time !== e.time}
					<span
						class="absolute top-full -z-10 w-1.5 -translate-x-1/2 before:absolute before:inset-y-0 before:left-1/2 before:border-l before:border-dashed before:border-current group-hover:before:border-solid {ata ? maintenanceColor : moveColor} {ata ? '' : faded}"
						data-line={ata ? 'ata' : group.clamped ? 'edge' : 'move'}
						style:--tick-height={markers.rowHeight - 7 + 'px'}
						style:height={'calc(100cqh + ' + offset + 'px)'}
						style:left={((e.time - min) / (max - min)) * plotWidth - group.left + 'px'}
					></span>
				{/if}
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
						{#if e.kind === 'maintenance' && e.ata}<span class="ml-auto">ATA {e.ata}</span>{/if}
					</div>
					{#if e.kind !== 'maintenance'}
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

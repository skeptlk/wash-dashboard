<script lang="ts">
	import { ChevronDown } from '@lucide/svelte';
	import { Button } from '#lib/shared/ui/button/index.js';
	import * as Command from '#lib/shared/ui/command/index.js';
	import { Label } from '#lib/shared/ui/label/index.js';
	import * as Popover from '#lib/shared/ui/popover/index.js';

	type Item = {
		id: string;
		text: string;
		description?: string | null;
		tail?: string;
		pos?: number;
		group?: string;
	};
	let {
		title,
		value,
		items,
		selected,
		onchange,
		large = false,
		limit
	}: {
		title: string;
		value: string;
		items: Item[];
		selected: string[];
		onchange: (ids: string[]) => void;
		large?: boolean;
		limit: number;
	} = $props();

	const groups = $derived([...new Set(items.map((item) => item.group))]);
	const atLimit = $derived(selected.length >= limit);

	function toggle(id: string) {
		onchange(selected.includes(id) ? selected.filter((v) => v !== id) : [...selected, id]);
	}
</script>

<div class="grid min-w-0 gap-2">
	<Label for={title}>{title}</Label>
	<Popover.Root>
		<Popover.Trigger id={title}>
			{#snippet child({ props })}
				<Button
					{...props}
					variant="outline"
					class="min-w-0 justify-between"
					role="combobox"
					aria-label={title + ', ' + value}
					title={value}
				>
					<span class="truncate">{value || 'Выбрать'}</span><ChevronDown class="text-muted-foreground" />
				</Button>
			{/snippet}
		</Popover.Trigger>
		<Popover.Content
			align="start"
			collisionPadding={10}
			class={large
				? 'w-max min-w-(--bits-popover-anchor-width) max-w-[calc(100vw-20px)] p-0'
				: 'w-(--bits-popover-anchor-width) min-w-72 max-w-[calc(100vw-20px)] p-0'}
			aria-label={title}
		>
			<Command.Root label={title}>
				<Command.Input aria-label={'Поиск ' + title} placeholder="Поиск..." />
				<Command.List
					class={large
						? 'max-h-[min(32rem,calc(var(--bits-popover-content-available-height)-5rem))]'
						: undefined}
				>
					<Command.Empty>Нет совпадений</Command.Empty>
					{#each groups as group (group)}
						<Command.Group heading={group}>
							{#each items.filter((item) => item.group === group) as item (item.id)}
								<Command.Item
									value={item.id}
									keywords={[item.text, item.description ?? item.tail ?? '', group ?? '']}
									data-checked={selected.includes(item.id)}
									disabled={atLimit && !selected.includes(item.id)}
									onSelect={() => toggle(item.id)}
								>
									{item.text}
									{#if item.description}
										<span class="text-muted-foreground text-xs">{item.description}</span>
									{:else if item.tail}
										<span class="text-muted-foreground">{item.tail} / pos. {item.pos}</span>
									{/if}
								</Command.Item>
							{/each}
						</Command.Group>
					{/each}
				</Command.List>
				{#if atLimit}<p class="p-2 text-sm text-muted-foreground" role="status">
						Выбрано максимум — {limit}
					</p>{/if}
			</Command.Root>
		</Popover.Content>
	</Popover.Root>
</div>

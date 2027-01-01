<script lang="ts">
	import { onMount } from 'svelte';
	import { ChartColumn, Moon, Pencil, Sun } from '@lucide/svelte';
	import { Button } from '#lib/shared/ui/button/index.js';
	import { Label } from '#lib/shared/ui/label/index.js';
	import * as Select from '#lib/shared/ui/select/index.js';
	import * as ToggleGroup from '#lib/shared/ui/toggle-group/index.js';
	import Calendar from '#lib/features/filters/Calendar.svelte';
	import Picker from '#lib/features/filters/Picker.svelte';
	import Settings from '#lib/features/filters/Settings.svelte';
	import Chart from '#lib/widgets/trends/Chart.svelte';
	import Overview from '#lib/widgets/trends/Overview.svelte';
	import { TrendCache, type Selection } from '#lib/entities/trends/cache.js';
	import {
		colors,
		defaultSettings,
		filterEvents,
		periodFor,
		presets,
		toDay,
		type Catalog,
		type Trends,
		type Period
	} from '#lib/entities/trends/model.js';

	let catalog = $state.raw<Catalog>({ engines: [], parameters: [], ata_codes: [] });
	const ataCodes = $derived(new Map(catalog.ata_codes.map((entry) => [entry.code, entry])));
	const cache = new TrendCache();
	let view = $state.raw<{
		data: Trends;
		selection: Selection;
		period: Period;
		model: string;
		tails: string[];
	}>();
	let loading = $state(false);
	let retry = $state(0);
	let model = $state('');
	let engines = $state<string[]>([]);
	let parameters = $state<string[]>([]);
	let settings = $state({ ...defaultSettings });
	let dark = $state(false);
	let editing = $state(true);
	let error = $state('');
	let period = $state<Period>([0, 0]);

	const available = $derived(catalog.engines.filter((e) => settings.removed || !e.removed));
	const models = $derived(
		[...new Set(available.map((e) => e.model))].sort(
			(a, b) => Number(b === 'A320-200') - Number(a === 'A320-200')
		)
	);
	const options = $derived(available.filter((e) => e.model === model));
	const family = $derived(options[0]?.family);
	const selected = $derived(options.filter((e) => engines.includes(e.id)));
	const tails = $derived([...new Set(selected.map((e) => e.registration))]);
	const bounds = $derived<Period>(
		selected.length
			? [
					Math.min(...selected.map((e) => toDay(e.first_day))),
					Math.max(...selected.map((e) => toDay(e.last_day)))
				]
			: [0, 0]
	);
	const choices = $derived(
		catalog.parameters
			.filter((p) => p.family === family)
			.map((p) => ({
				id: p.id,
				text: p.id.split('@')[0],
				description: p.description,
				group: p.id.endsWith('@TAKEOFF') ? 'Takeoff' : 'Cruise'
			}))
			.sort(
				(a, b) =>
					b.group.localeCompare(a.group) ||
					Number(b.id.startsWith('EGTHDM@')) - Number(a.id.startsWith('EGTHDM@'))
			)
	);
	const active = $derived(
		[...presets].reverse().find((key) => periodFor(key, bounds).every((n, i) => n === period[i]))
	);
	const overview = $derived(view?.data.series.find((r) => r.times.length) ?? view?.data.series[0]);

	function chooseEngines(ids: string[], reset = false) {
		const keep = !reset && engines.length && ids.length;
		engines = ids;
		const start = Math.max(bounds[0], period[0]);
		const end = Math.min(bounds[1], period[1]);
		period = keep && start <= end ? [start, end] : periodFor('3m', bounds);
	}
	function chooseModel(next: string) {
		model = next;
		const pair = options.filter((e) => e.registration === 'RA-73418' && !e.removed);
		const latest = options.reduce((last, e) => (last.last_day > e.last_day ? last : e));
		const defaults = pair.length
			? pair
			: options.filter((e) => e.registration === latest.registration && !e.removed);
		chooseEngines(
			defaults.length
				? defaults
						.slice(0, 2)
						.map((e) => e.id)
						.sort()
				: [latest.id],
			true
		);
		parameters = [
			choices.some((p) => p.id === 'EGTHDM@CRUISE') ? 'EGTHDM@CRUISE' : 'EGTHDM@TAKEOFF',
			'DEGT@CRUISE'
		].filter((id) => choices.some((p) => p.id === id));
		if (!parameters.length && choices.length) parameters = [choices[0].id];
	}
	$effect(() => {
		document.documentElement.classList.toggle('dark', dark);
	});
	onMount(async () => {
		try {
			dark = localStorage.getItem('ecm-theme') === 'dark';
		} catch {
			/* Storage can be disabled. */
		}
		try {
			const response = await fetch('/api/catalog');
			if (!response.ok) throw new Error();
			catalog = (await response.json()) as Catalog;
			if (models.length) chooseModel(models[0]);
			else error = 'В каталоге нет двигателей';
		} catch {
			error = 'Не удалось загрузить каталог ECM';
		}
	});
	$effect(() => {
		if (!model) return;
		if (!models.includes(model) && models.length) chooseModel(models[0]);
		else if (selected.length !== engines.length) chooseEngines(selected.map((e) => e.id));
	});
	$effect(() => {
		if (!family) return;
		void retry;
		error = '';
		loading = false;
		if (!engines.length || !parameters.length) {
			view = undefined;
			return;
		}
		const selection: Selection = {
			family, engines, parameters, start: period[0], end: period[1],
			window: settings.window, events: settings.maintenance, onwing: true
		};
		const display = () => {
			const data = cache.read(selection);
			data.events = filterEvents(data.events, ataCodes, settings.groups);
			view = { data, selection, period: [selection.start, selection.end], model, tails };
		};
		if (!cache.missing(selection).length) {
			display();
			return;
		}
		loading = true;
		let current = true;
		async function load() {
			try {
				await cache.load(selection, () => current);
				if (current) display();
			} catch {
				if (current) error = 'Не удалось загрузить данные из Quack';
			} finally {
				if (current) loading = false;
			}
		}
		const timer = setTimeout(() => void load(), 100);
		return () => {
			current = false;
			clearTimeout(timer);
		};
	});
</script>

<svelte:head><title>ECM — Тренды двигателей</title></svelte:head>
<nav
	class="flex items-center gap-2 border-b bg-sidebar p-2 md:fixed md:inset-y-0 md:w-16 md:flex-col md:border-r md:border-b-0 md:py-5"
	aria-label="Режим просмотра"
>
	<Button
		size="icon"
		variant={editing ? 'ghost' : 'secondary'}
		aria-label="Только графики"
		title="Только графики"
		aria-pressed={!editing}
		onclick={() => (editing = false)}
	>
		<ChartColumn />
	</Button>
	<Button
		size="icon"
		variant={editing ? 'secondary' : 'ghost'}
		aria-label="Показать фильтры"
		title="Показать фильтры"
		aria-pressed={editing}
		onclick={() => (editing = true)}
	>
		<Pencil />
	</Button>
	<Button
		size="icon"
		variant="ghost"
		class="ml-auto md:mt-auto md:ml-0"
		aria-label="Сменить тему"
		title="Сменить тему"
		onclick={() => {
			dark = !dark;
			try {
				localStorage.setItem('ecm-theme', dark ? 'dark' : 'light');
			} catch {
				/* Session only. */
			}
		}}
	>
		{#if dark}<Sun />{:else}<Moon />{/if}
	</Button>
</nav>
<main class="px-3 pb-12 md:ml-16 md:px-5 lg:pl-8 lg:pr-12">
	{#if model && editing}
		<header
			class="grid grid-cols-2 items-end gap-3 border-b py-3 lg:grid-cols-[12rem_12rem_15rem_max-content]"
		>
			<div class="grid gap-2">
				<Label for="model">Тип ВС</Label>
				<Select.Root
					type="single"
					value={model}
					items={models.map((value) => ({ value, label: value }))}
					onValueChange={chooseModel}
				>
					<Select.Trigger id="model" class="w-full"><Select.Value /></Select.Trigger>
					<Select.Content>
						{#each models as name (name)}
							<Select.Item value={name} label={name}>{name}</Select.Item>
						{/each}
					</Select.Content>
				</Select.Root>
			</div>
			<Picker
				title="Двигатели"
				limit={6}
				selected={engines}
				value={engines.join(', ')}
				onchange={chooseEngines}
				items={options.map((e) => ({ id: e.id, text: e.id, tail: e.registration, pos: e.pos }))}
			/>
			<div class="col-span-2 grid gap-2 sm:col-span-1">
				<Label for="period">Период</Label>
				<Calendar bind:period {bounds} disabled={!selected.length} />
			</div>
			<ToggleGroup.Root
				type="single"
				variant="outline"
				aria-label="Быстрый выбор периода"
				class="col-span-2 sm:col-span-1"
				disabled={!selected.length}
				bind:value={
					() => active ?? '',
					(key: string) => {
						if (key) period = periodFor(key, bounds);
					}
				}
			>
				{#each presets as key (key)}
					<ToggleGroup.Item value={key}>{key}</ToggleGroup.Item>
				{/each}
			</ToggleGroup.Root>
			<div class="col-span-2 min-w-0 sm:col-span-1 lg:col-span-2">
				<Picker
					title="Параметры"
					large
					limit={8}
					items={choices}
					selected={parameters}
					value={parameters.map((id) => id.split('@')[0]).join(', ')}
					onchange={(ids: string[]) => (parameters = ids)}
				/>
			</div>
			<Settings bind:settings codes={catalog.ata_codes} />
		</header>
	{/if}
	{#if view}
		<h1 class="mt-3 font-semibold">
			{view.tails.join(', ')} — {#each view.selection.engines as id, i (id)}{#if i},&nbsp;{/if}<span
					class="inline-block border-b-2"
					style:border-color={colors(dark)[i]}
				>
					{id}
				</span>{/each} — {view.model}
		</h1>
	{/if}
	{#if error}
		<div class="flex items-center justify-center gap-3 py-3 text-sm text-muted-foreground" role="alert">
			{error}<Button variant="outline" onclick={() => model ? retry++ : location.reload()}>Повторить</Button>
		</div>
	{:else if model && (!engines.length || !parameters.length)}
		<p class="flex items-center justify-center gap-3 py-20 text-sm text-muted-foreground">
			Выберите двигатель и параметр для построения графика
		</p>
	{/if}
	{#if view}
		{#each view.selection.parameters as parameter (parameter)}
			<Chart
				data={view.data}
				engines={view.selection.engines}
				{parameter}
				description={catalog.parameters.find((p) => p.family === view?.selection.family && p.id === parameter)?.description}
				{bounds}
				bind:period={() => view!.period, (value: Period) => (period = value)}
				{dark}
			/>
		{/each}
		{#if overview}
			<div
				class="fixed inset-x-0 bottom-0 z-10 border-t bg-background px-3 py-2 md:left-16 md:px-5 lg:pl-8 lg:pr-12"
			>
				<Overview
					color={colors(dark)[view.selection.engines.indexOf(overview.engine)]}
					row={overview}
					{bounds}
					bind:period
				/>
			</div>
		{/if}
	{/if}
	{#if !error && (loading || !model)}
		<div class="pointer-events-none fixed inset-x-0 top-1/3 z-20 flex justify-center" role="status">
			<span class="rounded-lg border bg-popover px-3 py-2 text-sm text-popover-foreground shadow-sm">Загрузка...</span>
		</div>
	{/if}
</main>

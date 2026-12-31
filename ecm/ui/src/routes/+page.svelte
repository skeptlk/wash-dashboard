<script lang="ts">
	import { onMount } from 'svelte';
	import { Calendar as CalendarIcon, ChartColumn, Moon, Pencil, Sun } from '@lucide/svelte';
	import { Button } from '#lib/shared/ui/button/index.js';
	import { Label } from '#lib/shared/ui/label/index.js';
	import * as Popover from '#lib/shared/ui/popover/index.js';
	import * as Select from '#lib/shared/ui/select/index.js';
	import * as ToggleGroup from '#lib/shared/ui/toggle-group/index.js';
	import Calendar from '#lib/features/filters/Calendar.svelte';
	import Picker from '#lib/features/filters/Picker.svelte';
	import Settings from '#lib/features/filters/Settings.svelte';
	import Chart from '#lib/widgets/trends/Chart.svelte';
	import Overview from '#lib/widgets/trends/Overview.svelte';
	import {
		colors,
		isoDate,
		periodFor,
		presets,
		toDay,
		type Catalog,
		type Trends,
		type Period
	} from '#lib/entities/trends/model.js';

	let catalog = $state.raw<Catalog>({ engines: [], parameters: [] });
	let data = $state.raw<Trends>();
	let model = $state('');
	let engines = $state<string[]>([]);
	let parameters = $state<string[]>([]);
	let settings = $state({ window: 15, removed: false, maintenance: false });
	let dark = $state(false);
	let editing = $state(true);
	let calendar = $state(false);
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
	const overview = $derived(
		data?.series.find((s) => s.parameter === parameters[0] && s.engine === engines[0]) ?? data?.series[0]
	);
	const format = (n: number) => isoDate(n).split('-').reverse().join('.');

	function chooseEngines(ids: string[]) {
		engines = ids;
		period = periodFor('3m', bounds);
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
				: [latest.id]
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
		if (!model) return;
		data = undefined;
		error = '';
		if (!engines.length || !parameters.length) return;
		const controller = new AbortController();
		const body = JSON.stringify({ family, engines, parameters });
		void fetch('/api/trends', {
			method: 'POST',
			headers: { 'content-type': 'application/json' },
			body,
			signal: controller.signal
		})
			.then(async (response) => {
				if (!response.ok) throw new Error();
				const result = (await response.json()) as Trends;
				if (!controller.signal.aborted) data = result;
			})
			.catch(() => {
				if (!controller.signal.aborted) error = 'Не удалось загрузить данные из Quack';
			});
		return () => controller.abort();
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
				<Popover.Root bind:open={calendar}>
					<Popover.Trigger id="period" disabled={!selected.length}>
						{#snippet child({ props })}
							<Button {...props} variant="outline" class="justify-start">
								<CalendarIcon />
								{selected.length ? format(period[0]) + ' – ' + format(period[1]) : 'Выберите двигатель'}
							</Button>
						{/snippet}
					</Popover.Trigger>
					<Popover.Content align="start" collisionPadding={10} class="w-auto p-0" aria-label="Период">
						<Calendar
							{period}
							{bounds}
							select={(value: Period) => {
								period = value;
								calendar = false;
							}}
						/>
					</Popover.Content>
				</Popover.Root>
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
			<Settings bind:settings />
		</header>
	{/if}
	{#if selected.length}
		<h1 class="mt-3 font-semibold">
			{tails.join(', ')} — {#each engines as id, i (id)}{#if i},&nbsp;{/if}<span
					class="inline-block border-b-2"
					style:border-color={colors(dark)[i]}
				>
					{id}
				</span>{/each} — {model}
		</h1>
	{/if}
	{#if error}
		<div class="flex items-center justify-center gap-3 py-20 text-sm text-muted-foreground" role="alert">
			{error}<Button variant="outline" onclick={() => location.reload()}>Повторить</Button>
		</div>
	{:else if model && (!engines.length || !parameters.length)}
		<p class="flex items-center justify-center gap-3 py-20 text-sm text-muted-foreground">
			Выберите двигатель и параметр для построения графика
		</p>
	{:else if data}
		{#each parameters as parameter (parameter)}
			<Chart
				{data}
				{engines}
				{parameter}
				description={choices.find((item) => item.id === parameter)?.description}
				{bounds}
				bind:period
				windowSize={settings.window}
				maintenance={settings.maintenance}
				{dark}
			/>
		{/each}
		{#if overview}
			<div
				class="fixed inset-x-0 bottom-0 z-10 border-t bg-background px-3 py-2 md:left-16 md:px-5 lg:pl-8 lg:pr-12"
			>
				<Overview
					color={colors(dark)[engines.indexOf(overview.engine)]}
					row={overview}
					{bounds}
					bind:period
					windowSize={settings.window}
				/>
			</div>
		{/if}
	{:else}
		<div class="flex items-center justify-center gap-3 py-20 text-sm text-muted-foreground" role="status">
			Загрузка...
		</div>
	{/if}
</main>

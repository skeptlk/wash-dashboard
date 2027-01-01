<script lang="ts">
	import { Calendar as CalendarIcon } from '@lucide/svelte';
	import * as InputGroup from '#lib/shared/ui/input-group/index.js';
	import * as Popover from '#lib/shared/ui/popover/index.js';
	import { RangeCalendar } from '#lib/shared/ui/range-calendar/index.js';
	import { parseDate, type DateValue } from '@internationalized/date';
	import { MediaQuery } from 'svelte/reactivity';
	import { isoDate, parsePeriod, toDay, type Period } from '#lib/entities/trends/model.js';

	let { period = $bindable(), bounds, disabled }: { period: Period; bounds: Period; disabled: boolean } =
		$props();
	const wide = new MediaQuery('(min-width: 768px)');
	const date = (n: number) => parseDate(isoDate(n));
	const format = (p: Period) => p.map((n) => isoDate(n).split('-').reverse().join('.')).join(' – ');
	let open = $state(false);
	let text = $derived(disabled ? '' : format(period));
	let rejected = $state(false);
	const invalid = $derived(rejected && !disabled && text !== format(period));

	function apply() {
		if (disabled || text === format(period)) return;
		const next = parsePeriod(text, bounds);
		if (next) period = next;
		else rejected = true;
	}
</script>

<InputGroup.Root>
	<InputGroup.Input
		id="period"
		{disabled}
		placeholder={disabled ? 'Выберите двигатель' : 'ДД.ММ.ГГГГ – ДД.ММ.ГГГГ'}
		bind:value={text}
		aria-invalid={invalid}
		aria-describedby={invalid ? 'period-error' : undefined}
		oninput={() => (rejected = false)}
		onblur={apply}
		onkeydown={(e: KeyboardEvent) => {
			if (e.key === 'Enter') apply();
			if (e.key === 'Escape') text = format(period);
			if (e.key === 'ArrowDown') {
				e.preventDefault();
				open = true;
			}
		}}
	/>
	<InputGroup.Addon>
		<Popover.Root bind:open>
			<Popover.Trigger {disabled}>
				{#snippet child({ props })}
					<InputGroup.Button {...props} size="icon-xs" aria-label="Открыть календарь">
						<CalendarIcon />
					</InputGroup.Button>
				{/snippet}
			</Popover.Trigger>
			<Popover.Content
				align="start"
				sideOffset={10}
				collisionPadding={10}
				class="w-auto p-0"
				aria-label="Период"
			>
				<RangeCalendar
					locale="ru"
					weekStartsOn={1}
					disableDaysOutsideMonth
					numberOfMonths={wide.current ? 2 : 1}
					minValue={date(bounds[0])}
					maxValue={date(bounds[1])}
					calendarLabel="Период"
					placeholder={date(period[1]).subtract({ months: wide.current ? 1 : 0 })}
					value={{ start: date(period[0]), end: date(period[1]) }}
					onValueChange={({ start, end }: { start?: DateValue; end?: DateValue }) => {
						if (start && end) {
							period = [toDay(start.toString()), toDay(end.toString())];
							open = false;
						}
					}}
				/>
			</Popover.Content>
		</Popover.Root>
	</InputGroup.Addon>
</InputGroup.Root>
{#if invalid}
	<p class="text-xs text-destructive" role="alert" id="period-error">
		Укажите даты по порядку в пределах {format(bounds)}.
	</p>
{/if}

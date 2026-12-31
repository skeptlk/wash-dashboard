<script lang="ts">
	import { RangeCalendar } from '#lib/shared/ui/range-calendar/index.js';
	import { parseDate, type DateValue } from '@internationalized/date';
	import { MediaQuery } from 'svelte/reactivity';
	import { isoDate, toDay, type Period } from '#lib/entities/trends/model.js';

	let { period, bounds, select }: { period: Period; bounds: Period; select: (p: Period) => void } =
		$props();
	const wide = new MediaQuery('(min-width: 768px)');
	const date = (n: number) => parseDate(isoDate(n));
</script>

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
		if (start && end) select([toDay(start.toString()), toDay(end.toString())]);
	}}
/>

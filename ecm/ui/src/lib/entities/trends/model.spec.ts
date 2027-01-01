import { expect, it } from 'vitest';
import { ataOptions } from './ata';
import { day, eventLabel, filterEvents, markerGroups, parsePeriod, periodFor, smooth, toDay, zoomPeriod, type Period } from './model';

it('filters maintenance before grouping nearby markers and leaves cached events intact', () => {
	const base = { time: 5, engine: '42', reason: null };
	const move = { ...base, kind: 'installed' as const, registration: 'RA-73418', pos: 1 };
	const record = (ata: string | null) => ({ ...base, kind: 'maintenance' as const, ata });
	const events = [move, record('330'), record('243'), record('450'), record(null), record('153')];
	const wash = { code: '330', description: 'Water wash', group_name: 'Промывки' };
	const vbv = { code: '243', description: 'Re-greasing', group_name: 'VBV и VSV' };
	const fuel = { code: '153', description: 'HMU', group_name: 'Топливная система' };
	const codes = new Map([[wash.code, wash], [vbv.code, vbv], [fuel.code, fuel]]);
	const filtered = filterEvents(events, codes, ['Engine Wash']);
	expect(filtered).toEqual([move, { ...record('330'), details: wash }]);
	expect(markerGroups(filtered, 0, 10, 300).maintenance[0].labels.map(eventLabel)).toEqual(['330']);
	expect(filterEvents(events, codes, ['Other'])).toEqual([move, record('450'), record(null), { ...record('153'), details: fuel }]);
	expect(filterEvents(events, codes, ['VBV and VSV', 'Engine Wash']).map(eventLabel))
		.toEqual(['Installed on RA-73418', '330', '243']);
	expect(filterEvents(events, codes, null)).toHaveLength(6);
	expect(events[1]).not.toHaveProperty('details');
});

it('lists seven distinct marker colors and compacts only consecutive code runs', () => {
	const options = ataOptions(['245', '241', '244', '243', '242', '121', '120'].map((code) => ({
		code, group_name: 'VBV и VSV', description: ''
	})));
	expect(options.map((option) => option.name)).toEqual([
		'Engine Wash', 'Fan', 'APU', 'Group Requests', 'VBV and VSV', 'EGT and ITT', 'Other'
	]);
	expect(new Set(options.map((option) => option.color)).size).toBe(7);
	expect(options[4].subtitle).toBe('120, 121, 241–245');
});

it('accepts inclusive typed dates and rejects invalid, reversed or unavailable ranges', () => {
	const bounds: Period = [toDay('2024-02-29'), toDay('2024-03-31')];
	expect(parsePeriod('29.02.2024 – 31.03.2024', bounds)).toEqual(bounds);
	expect(parsePeriod('29.02.2024-29.02.2024', bounds)).toEqual([bounds[0], bounds[0]]);
	expect(parsePeriod('30.02.2024 – 31.03.2024', bounds)).toBeUndefined();
	expect(parsePeriod('31.03.2024 – 29.02.2024', bounds)).toBeUndefined();
	expect(parsePeriod('28.02.2024 – 31.03.2024', bounds)).toBeUndefined();
	expect(parsePeriod('29.02.2024 – 01.04.2024', bounds)).toBeUndefined();
	expect(parsePeriod('29.02.2024 – ', bounds)).toBeUndefined();
});

it('groups nearby ATA labels while preserving each maintenance record and the period bounds', () => {
	const event = (time: number, ata: string | null) => ({ kind: 'maintenance' as const, time, ata, engine: '42', reason: null });
	const events = [event(0, '010'), event(0, '010'), event(1, '330'), event(9, null), event(10, '401')];
	const groups = markerGroups(events, 0, 10, 100).maintenance;
	expect(groups.map((group) => group.labels.map(eventLabel))).toEqual([['010', '330'], ['ТО']]);
	expect(groups.flatMap((group) => group.events)).toEqual(events.slice(0, 4));
	expect(markerGroups(events, 0, 10, 600).maintenance).toHaveLength(3);
});

it('keeps zoom within the current period after a chart scale change', () => {
	expect(zoomPeriod([10, 20], 2 * day, 5 * day)).toEqual([10, 20]);
	expect(zoomPeriod([10, 20], 15 * day, 21 * day)).toEqual([15, 20]);
	expect(zoomPeriod([10, 20], 12 * day, 12.5 * day)).toEqual([12, 12]);
});

it('smooths consecutive readings including history before the visible period', () => {
	expect([...smooth(Float64Array.of(12, 14, 16, 20), 2, [10])]).toEqual([10, 13, 15, 18]);
});

it('clamps a month at leap day and stays inside the report history', () => {
	const last = toDay('2024-03-31');
	expect(periodFor('1m', [0, last])).toEqual([toDay('2024-02-29'), last]);
	expect(periodFor('YTD', [last - 4, last])).toEqual([last - 4, last]);
});

it('keeps nearby changes on separate rows on a narrow plot, apart from ATA codes', () => {
	const base = { engine: '697693', reason: null, pos: 1 };
	const groups = markerGroups([
		{ ...base, time: 5, kind: 'removed', registration: 'RA-73420' },
		{ ...base, time: 5, kind: 'maintenance', ata: '331' },
		{ ...base, time: 6, kind: 'installed', registration: 'RA-73418' }
	], 0, 10, 260);
	expect(groups.moveRows).toBe(2);
	expect(groups.rowHeight).toBe(36);
	const events = groups.onwing.flatMap((g) => g.events);
	expect(markerGroups(events, 0, 10, 300).moveRows).toBe(1);
	expect(markerGroups(events, 0, 10, 300, false).rowHeight).toBe(20);
	expect(groups.onwing.map((g) => eventLabel(g.labels[0]))).toEqual(['Removed from RA-73420', 'Installed on RA-73418']);
	expect(groups.onwing.every((g) => g.left >= 0 && g.left + g.width <= 260)).toBe(true);
	expect(groups.maintenance[0].labels.map(eventLabel)).toEqual(['331']);
});

it('pairs nearby changes by engine, with removals on the left and installations on the right', () => {
	const a = { engine: '697693', reason: null, pos: 1 };
	const b = { ...a, engine: '569309' };
	const { onwing, moveRows } = markerGroups([
		{ ...a, time: 40, kind: 'removed', registration: 'RA-73420' },
		{ ...b, time: 48, kind: 'removed', registration: 'RA-73424' },
		{ ...b, time: 50, kind: 'installed', registration: 'RA-73403' },
		{ ...a, time: 53, kind: 'installed', registration: 'RA-73418' }
	], 0, 100, 1000);
	expect(moveRows).toBe(2);
	expect(onwing).toHaveLength(4);
	for (const { row, left, width, events: [event] } of onwing) {
		expect(row).toBe(event.engine === a.engine ? 0 : 1);
		if (event.kind === 'removed') expect(left + width).toBeLessThan(event.time * 10);
		else expect(left).toBeGreaterThan(event.time * 10);
	}
});

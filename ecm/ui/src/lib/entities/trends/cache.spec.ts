import { expect, it, vi } from 'vitest';
import { TrendCache, type Selection } from './cache';

const selection: Selection = {
	family: 'A320',
	engines: ['1', '2'],
	parameters: ['A@CRUISE', 'B@TAKEOFF'],
	start: 6,
	end: 11,
	window: 2,
	events: false,
	onwing: true
};

it('only requests missing engines, parameters and events and remembers empty intervals', () => {
	const cache = new TrendCache();
	const [initial] = cache.missing(selection);
	expect(initial).toEqual({ ...selection, prefix_only: false });
	cache.store(initial, { series: [], events: [] });
	expect(cache.missing({ ...selection, engines: ['2'] })).toEqual([]);
	expect(cache.missing({ ...selection, engines: ['1', '2', '3'] })).toEqual([
		{ ...initial, engines: ['3'] }
	]);
	expect(cache.missing({ ...selection, parameters: [...selection.parameters, 'C'] })).toEqual([
		{ ...initial, onwing: false, parameters: ['C'] }
	]);
	expect(cache.missing({ ...selection, events: true })).toEqual([
		{ ...initial, events: true, onwing: false, parameters: [] }
	]);
	expect(cache.missing({ ...selection, family: 'B737' })).toHaveLength(1);
});

it('fills gaps on both sides, joins sorted typed arrays and reuses them on zoom', () => {
	const cache = new TrendCache();
	const s = { ...selection, engines: ['1'], parameters: ['A'], start: 0, end: 11 };
	function add(start: number, end: number) {
		const [request] = cache.missing({ ...s, start, end });
		cache.store(request, {
			series: [{ engine: '1', parameter: 'A', times: [start, end], readings: [2, 4], prefix: [3] }],
			events: []
		});
	}
	add(6, 11);
	expect(cache.missing(s).map((q) => [q.start, q.end])).toEqual([[0, 5]]);
	add(1, 3);
	expect(cache.missing(s).map((q) => [q.start, q.end])).toEqual([
		[0, 0],
		[4, 5]
	]);
	add(4, 5);
	cache.store(cache.missing(s)[0], { series: [], events: [] });
	expect(cache.missing(s)).toEqual([]);
	const [row] = cache.read(s).series;
	expect(row.times).toEqual(Float64Array.of(1, 3, 4, 5, 6, 11));
	expect(row.means).toEqual(Float64Array.of(3, 3, 3, 3, 3, 3));
	expect(cache.read({ ...s, start: 5 }).series[0]).toBe(row);
	const next = { ...s, window: 3 };
	const [prefix] = cache.missing(next);
	expect(prefix.prefix_only).toBe(true);
	cache.store(prefix, {
		series: [{ engine: '1', parameter: 'A', prefix: [11, 12] }],
		events: []
	});
	const [updated] = cache.read(next).series;
	expect(updated.readings).toBe(row.readings);
	expect(updated.means[1]).toBe(12);
});

it('shares a pending interval and replans after a quick selection change', async () => {
	const cache = new TrendCache();
	const fetch = vi.fn(() => Promise.resolve(Response.json({ series: [], events: [] })));
	vi.stubGlobal('fetch', fetch);
	try {
		let active = true;
		const first = cache.load(selection, () => active);
		active = false;
		const next = { ...selection, start: 0 };
		await Promise.all([first, cache.load(next, () => true)]);
		expect(fetch).toHaveBeenCalledTimes(2);
		expect(cache.missing(next)).toEqual([]);
	} finally {
		vi.unstubAllGlobals();
	}
});

it('caches maintenance and engine changes independently', () => {
	const cache = new TrendCache();
	const both = { ...selection, events: true };
	const base = { engine: '1', time: 600000, reason: null };
	const removed = { ...base, kind: 'removed' as const, pos: 1, registration: 'RA-73420' };
	const ata = { ...base, kind: 'maintenance' as const, ata: '330' };
	cache.store(cache.missing(both)[0], { series: [], events: [removed, ata] });
	expect(cache.read(selection).events).toEqual([removed]);
	expect(cache.read({ ...both, onwing: false }).events).toEqual([ata]);
	expect(cache.missing(both)).toEqual([]);
});

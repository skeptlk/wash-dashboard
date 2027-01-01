import { ataGroup, type AtaCode } from './ata';

export type Engine = {
	family: string;
	model: string;
	id: string;
	registration: string;
	pos: number;
	first_day: string;
	last_day: string;
	removed: boolean;
};

export const defaultSettings = {
	window: 15,
	maintenance: false,
	removed: false,
	groups: null as string[] | null
};

export type Catalog = {
	engines: Engine[];
	parameters: { family: string; id: string; description: string | null }[];
	ata_codes: AtaCode[];
};

export type Series = {
	engine: string;
	parameter: string;
	times: Float64Array;
	readings: Float64Array;
	means: Float64Array;
};
export type TrendEvent = { engine: string; time: number; reason: string | null } & (
	| { kind: 'maintenance'; ata: string | null; details?: AtaCode }
	| { kind: 'removed' | 'installed'; registration: string | null; pos: number | null }
);
export type Trends = {
	series: Series[];
	events: TrendEvent[];
};
export type Period = [number, number]; // UTC days since epoch, both ends included
export const day = 86400;
export const toDay = (iso: string) => Date.parse(iso) / (day * 1000);
export const isoDate = (n: number) => new Date(n * day * 1000).toISOString().slice(0, 10);
export const presets = ['1m', '3m', '6m', 'YTD', '1y', 'All'];

export function parsePeriod(text: string, [first, last]: Period): Period | undefined {
	const parts = text.trim().split(/\s*[-–—]\s*/);
	if (parts.length !== 2) return;
	const [start, end] = parts.map((part) => {
		const iso = part.split('.').reverse().join('-');
		if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return NaN;
		const n = toDay(iso);
		return Number.isFinite(n) && isoDate(n) === iso ? n : NaN;
	});
	if (first <= start && start <= end && end <= last) return [start, end];
}

export function filterEvents(events: TrendEvent[], codes: ReadonlyMap<string, AtaCode>, groups: string[] | null) {
	const visible: TrendEvent[] = [];
	for (const event of events) {
		if (event.kind !== 'maintenance') {
			visible.push(event);
			continue;
		}
		const details = codes.get(event.ata?.trim() ?? '');
		if (!groups || groups.includes(ataGroup(details).name)) {
			visible.push({ ...event, details });
		}
	}
	return visible;
}

export function eventLabel(event: TrendEvent) {
	if (event.kind === 'maintenance') return event.ata?.trim() || 'ТО';
	const action = event.kind === 'removed' ? 'Removed from' : 'Installed on';
	return action + ' ' + (event.registration ?? '—');
}

export function markerGroups(events: TrendEvent[], min: number, max: number, width: number, multiple = true) {
	type Group = { left: number; width: number; row: number; clamped?: boolean; events: TrendEvent[]; labels: TrendEvent[] };
	const maintenance: Group[] = [];
	const onwing: Group[] = [];
	const engineRows = new Map<string, number>();
	let moveRows = 0;
	for (const event of events) {
		if (!width || event.time < min || event.time >= max) continue;
		const x = ((event.time - min) / (max - min)) * width;
		if (event.kind === 'maintenance') {
			const left = Math.max(0, Math.min(x - 14, width - 28));
			let group = maintenance.at(-1);
			if (!group || left - group.left >= 30) {
				group = { left, width: 28, row: 0, events: [], labels: [] };
				maintenance.push(group);
			}
			group.events.push(event);
			if (!group.labels.some((e) => eventLabel(e) === eventLabel(event))) group.labels.push(event);
			continue;
		}

		const size = Math.min(width, 140);
		const anchor = event.kind === 'removed' ? x - size - 5 : x + 5;
		const left = Math.max(0, Math.min(anchor, width - size));
		// Start each engine on its own row and wrap only overlapping labels.
		if (!engineRows.has(event.engine)) engineRows.set(event.engine, moveRows);
		let row = engineRows.get(event.engine)!;
		while (onwing.some((g) => g.row === row && Math.abs(g.left - left) < size + 4)) row++;
		moveRows = Math.max(moveRows, row + 1);
		onwing.push({ left, width: size, row, clamped: left !== anchor, events: [event], labels: [event] });
	}
	onwing.sort((a, b) => a.row - b.row);
	return { maintenance, onwing, moveRows, rowHeight: multiple ? 36 : 20 };
}

export function periodFor(key: string, [first, last]: Period): Period {
	const end = new Date(last * day * 1000);
	const month = end.getUTCMonth();
	const year = end.getUTCFullYear();
	if (key === 'All') return [first, last];
	const offset = key === '1y' ? 12 : parseInt(key);
	const start =
		key === 'YTD'
			? Date.UTC(year, 0, 1)
			: Date.UTC(
					year,
					month - offset,
					Math.min(end.getUTCDate(), new Date(Date.UTC(year, month - offset + 1, 0)).getUTCDate())
				);
	return [Math.max(first, start / (day * 1000)), last];
}

export function zoomPeriod(period: Period, from: number, to: number): Period {
	const start = Math.max(period[0], Math.floor(from / day));
	const end = Math.min(period[1], Math.floor(to / day));
	return start <= end ? [start, end] : period;
}

export function smooth(values: Float64Array, window: number, prefix: number[] = []) {
	let sum = 0;
	return values.map((value, i) => {
		sum += value;
		if (i >= window) sum -= values[i - window];
		return prefix[i] ?? sum / Math.min(i + 1, window);
	});
}

export const colors = (dark: boolean) =>
	dark
		? ['#0099ff', '#ff8904', '#05df72', '#c084fc', '#fb7185', '#fde047']
		: ['#3983ff', '#ff7215', '#059669', '#9333ea', '#e11d48', '#ca8a04'];

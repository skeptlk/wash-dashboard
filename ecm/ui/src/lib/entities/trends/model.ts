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

export type Catalog = {
	engines: Engine[];
	parameters: { family: string; id: string }[];
};

export type Series = { engine: string; parameter: string; times: number[]; readings: number[] };
export type Trends = {
	series: Series[];
	events: { engine: string; time: number; ata: string | null; reason: string | null }[];
};
export type Period = [number, number]; // UTC days since epoch, both ends included
export const day = 86400;
export const toDay = (iso: string) => Date.parse(iso) / (day * 1000);
export const isoDate = (n: number) => new Date(n * day * 1000).toISOString().slice(0, 10);
export const presets = ['1m', '3m', '6m', 'YTD', '1y', 'All'];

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

export function smooth(values: number[], window: number) {
	let sum = 0;
	return values.map((value, i) => {
		sum += value;
		if (i >= window) sum -= values[i - window];
		return sum / Math.min(i + 1, window);
	});
}

const descriptions: Record<string, string> = {
	EGTHDM: 'EGT MARGIN WITH ADJUSTMENT',
	DEGT: 'EGT DEVIATION',
	GWFM: 'FUEL FLOW MARGIN'
};

export function label(id: string, withPhase = false) {
	const [code, phase] = id.split('@');
	const suffix = descriptions[code];
	return (withPhase ? code + ' ' + phase : code) + (suffix ? (withPhase ? ' - ' : ' ') + suffix : '');
}

export const colors = (dark: boolean) =>
	dark
		? ['#0099ff', '#ff8904', '#05df72', '#c084fc', '#fb7185', '#fde047']
		: ['#3983ff', '#ff7215', '#059669', '#9333ea', '#e11d48', '#ca8a04'];

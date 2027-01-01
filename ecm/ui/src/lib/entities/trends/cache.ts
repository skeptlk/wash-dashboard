import { smooth, type Series, type Trends } from './model';

export type Selection = {
	family: string;
	engines: string[];
	parameters: string[];
	start: number;
	end: number;
	window: number;
	events: boolean;
	onwing: boolean;
};
type Request = Selection & { prefix_only: boolean };
type Payload = {
	series: {
		engine: string;
		parameter: string;
		times?: number[];
		readings?: number[];
		prefix: number[];
	}[];
	events: Trends['events'];
};
type Block = {
	start: number;
	end: number;
	window: number;
	row?: Series;
	events?: Trends['events'];
};

function concat(a: Float64Array, b: Float64Array) {
	if (!a.length) return b;
	if (!b.length) return a;
	const result = new Float64Array(a.length + b.length);
	result.set(a);
	result.set(b, a.length);
	return result;
}

// Adjacent ranges contain disjoint UTC days, even when either response was empty.
function insert(blocks: Block[], block: Block) {
	blocks.push(block);
	blocks.sort((a, b) => a.start - b.start);
	for (let i = blocks.length - 1; i > 0; i--) {
		const a = blocks[i - 1],
			b = blocks[i];
		if (a.end + 1 !== b.start || a.window !== b.window) continue;
		if (a.row && b.row) {
			a.row = {
				...a.row,
				times: concat(a.row.times, b.row.times),
				readings: concat(a.row.readings, b.row.readings),
				means: concat(a.row.means, b.row.means)
			};
		} else if (a.events && b.events) a.events = a.events.concat(b.events);
		a.end = b.end;
		blocks.splice(i, 1);
	}
}

// Parameter IDs contain @, so event streams have separate keys in the same interval cache.
const streams = ['events', 'onwing'] as const;

export class TrendCache {
	private readonly ranges = new Map<string, Block[]>();

	private blocks(family: string, engine: string, parameter: string) {
		const key = JSON.stringify([family, engine, parameter]);
		if (!this.ranges.has(key)) this.ranges.set(key, []);
		return this.ranges.get(key)!;
	}

	missing(s: Selection) {
		const requests: Request[] = [];
		const keys = [...s.parameters, ...streams.filter((key) => s[key])];
		for (const engine of s.engines) {
			const gaps = new Map<string, Request>();
			for (const parameter of keys) {
				const add = (start: number, end: number, prefix_only = false) => {
					const key = [start, end, prefix_only].join('/');
					let gap = gaps.get(key);
					if (!gap) {
						gap = {
							...s,
							start,
							end,
							engines: [engine],
							parameters: [],
							events: false,
							onwing: false,
							prefix_only
						};
						gaps.set(key, gap);
					}
					if (parameter === 'events' || parameter === 'onwing') gap[parameter] = true;
					else gap.parameters.push(parameter);
				};
				let next = s.start;
				for (const block of this.blocks(s.family, engine, parameter)) {
					if (block.end < next) continue;
					if (block.start > s.end) break;
					if (next < block.start) add(next, block.start - 1);
					if (block.row && block.window !== s.window) add(block.start, block.end, true);
					next = block.end + 1;
				}
				if (next <= s.end) add(next, s.end);
			}
			for (const gap of gaps.values()) {
				const same = requests.find(
					(r) =>
						r.start === gap.start &&
						r.end === gap.end &&
						r.events === gap.events &&
						r.onwing === gap.onwing &&
						r.prefix_only === gap.prefix_only &&
						r.parameters.length === gap.parameters.length &&
						r.parameters.every((p, i) => p === gap.parameters[i])
				);
				if (same) same.engines.push(engine);
				else requests.push(gap);
			}
		}
		return requests;
	}

	store(request: Request, response: Payload) {
		const { family, engines, parameters, start, end, window } = request;
		for (const engine of engines) {
			for (const parameter of parameters) {
				const blocks = this.blocks(family, engine, parameter);
				const input = response.series.find((r) => r.engine === engine && r.parameter === parameter);
				let cached: Series | undefined;
				if (request.prefix_only) {
					const index = blocks.findIndex((b) => b.start === start && b.end === end);
					if (index < 0) throw new Error('Missing cached range');
					cached = blocks.splice(index, 1)[0].row;
				}
				const times = cached?.times ?? new Float64Array(input?.times ?? []);
				const readings = cached?.readings ?? new Float64Array(input?.readings ?? []);
				const means = smooth(readings, window, input?.prefix);
				insert(blocks, { start, end, window, row: { engine, parameter, times, readings, means } });
			}
			for (const key of streams) {
				if (!request[key]) continue;
				const events = response.events.filter(
					(e) => e.engine === engine && (e.kind === 'maintenance') === (key === 'events')
				);
				insert(this.blocks(family, engine, key), { start, end, window: 0, events });
			}
		}
	}

	// Let an in-flight interval finish, then plan again against the latest selection.
	private pending?: Promise<void>;

	async load(s: Selection, current: () => boolean) {
		while (current()) {
			const [request] = this.missing(s);
			if (!request) return;
			if (this.pending) {
				// A failed older selection must not prevent the new one from loading.
				await this.pending.catch(() => undefined);
				continue;
			}
			this.pending = fetch('/api/trends', {
				method: 'POST',
				headers: { 'content-type': 'application/json' },
				body: JSON.stringify(request)
			}).then(async (response) => {
				if (!response.ok) throw new Error();
				this.store(request, (await response.json()) as Payload);
			});
			try {
				await this.pending;
			} finally {
				this.pending = undefined;
			}
		}
	}

	read(s: Selection): Trends {
		const series: Series[] = [],
			events: Trends['events'] = [];
		for (const engine of s.engines) {
			const covering = (parameter: string) =>
				this.blocks(s.family, engine, parameter).find((b) => b.start <= s.start && b.end >= s.end);
			for (const parameter of s.parameters) {
				const row = covering(parameter)?.row;
				if (row) series.push(row);
			}
			for (const key of streams) {
				if (s[key]) events.push(...(covering(key)?.events ?? []));
			}
		}
		return { series, events: events.sort((a, b) => a.time - b.time) };
	}
}

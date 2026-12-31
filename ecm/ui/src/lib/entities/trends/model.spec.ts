import { expect, it } from 'vitest';
import { periodFor, smooth, toDay } from './model';

it('smooths consecutive readings including history before the visible period', () => {
	expect(smooth([12, 14, 16, 20], 2)).toEqual([12, 13, 15, 18]);
});

it('clamps a month at leap day and stays inside the report history', () => {
	const last = toDay('2024-03-31');
	expect(periodFor('1m', [0, last])).toEqual([toDay('2024-02-29'), last]);
	expect(periodFor('YTD', [last - 4, last])).toEqual([last - 4, last]);
});

import { expect, it } from 'vitest';
import { day, periodFor, smooth, toDay, zoomPeriod } from './model';

it('keeps zoom within the current period after a chart scale change', () => {
	expect(zoomPeriod([10, 20], 2 * day, 5 * day)).toEqual([10, 20]);
	expect(zoomPeriod([10, 20], 15 * day, 21 * day)).toEqual([15, 20]);
	expect(zoomPeriod([10, 20], 12 * day, 12.5 * day)).toEqual([12, 12]);
});

it('smooths consecutive readings including history before the visible period', () => {
	expect(smooth([12, 14, 16, 20], 2)).toEqual([12, 13, 15, 18]);
});

it('clamps a month at leap day and stays inside the report history', () => {
	const last = toDay('2024-03-31');
	expect(periodFor('1m', [0, last])).toEqual([toDay('2024-02-29'), last]);
	expect(periodFor('YTD', [last - 4, last])).toEqual([last - 4, last]);
});

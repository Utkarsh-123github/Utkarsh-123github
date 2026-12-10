import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseCalendar, renderDashboard, buildOutputs, replaceSection, dashboardSection, START, END } from '../scripts/generate-work-graph.mjs';

const TODAY = '2026-12-10';
const DAY = 86_400_000;
const shift = (isoDate, n) => new Date(Date.parse(`${isoDate}T00:00:00Z`) + n * DAY).toISOString().slice(0, 10);

function fixture(n = 365, end = TODAY) {
  const cells = [], tips = [];
  for (let i = 0; i < n; i++) {
    const d = shift(end, -(n - i - 1));
    const count = i === 3 ? 1234 : i % 5;
    const level = i === 3 ? 4 : i % 5;
    const text = count === 0 ? 'No contributions' : `${count.toLocaleString('en-US')} contribution${count === 1 ? '' : 's'}`;
    cells.push(`<td id="day-${i}" data-date="${d}" data-level="${level}"></td>`);
    tips.push(`<tool-tip for="day-${i}">${text} on ${d}</tool-tip>`);
  }
  return cells.reverse().join('') + tips.join('');
}

const range = (start, end, html) => parseCalendar(html, TODAY, { start, end });
const titles = (svg) => [...svg.matchAll(/<title>(\d{4}-\d\d-\d\d): ([\d,]+) contributions<\/title>/g)].map((m) => m[0]);

test('counts and order', () => {
  const days = parseCalendar(fixture(), TODAY);
  assert.equal(days.length, 365);
  assert.equal(days.at(-1).date, TODAY);
  assert.equal(days[0].count, 0);
  assert.equal(days[1].count, 1);
  assert.deepEqual([days[3].count, days[3].level], [1234, 4]);
});

test('rejects incomplete, stale and malformed calendars', () => {
  assert.throws(() => parseCalendar(fixture(10), TODAY));
  assert.throws(() => parseCalendar(fixture().replace('for="day-3"', 'for="missing"'), TODAY));
  assert.throws(() => parseCalendar(fixture(365, shift(TODAY, -10)), TODAY));
  assert.throws(() => parseCalendar(fixture().replace(`data-date="${TODAY}"`, `data-date="${shift(TODAY, -1)}"`), TODAY));
});

test('rejects non-date or injected date values', () => {
  for (const bad of ['2026-13-40', '2026-02-30', '2026-1-1', 'abcd-ef-gh'])
    assert.throws(() => parseCalendar(fixture().replace(`data-date="${TODAY}"`, `data-date="${bad}"`), TODAY), /Invalid calendar date/);
});

test('explicit ranges: leap year, partial current year, gaps, duplicates', () => {
  assert.equal(range('2024-01-01', '2024-12-31', fixture(366, '2024-12-31')).length, 366);
  const n = 344; // Jan 1 – Dec 10, 2026
  const days = range('2026-01-01', TODAY, fixture(n + 2, TODAY));
  assert.equal(days.length, n);
  assert.equal(days[0].date, '2026-01-01');
  assert.throws(() => range('2025-01-01', '2025-12-31', fixture(364, '2025-12-31')));
  assert.throws(() => range('2025-01-01', '2025-12-31',
    fixture(365, '2025-12-31').replace('data-date="2025-12-31"', 'data-date="2025-12-30"')));
});

test('dashboard keeps every real day and total, in both themes', () => {
  const current = range('2026-01-01', TODAY, fixture(344, TODAY));
  const past = range('2025-01-01', '2025-12-31', fixture(365, '2025-12-31'));
  const expected = [...current, ...past].map((d) => `<title>${d.date}: ${d.count.toLocaleString('en-US')} contributions</title>`);
  for (const theme of ['light', 'dark']) {
    const svg = renderDashboard({ 2026: current, 2025: past }, theme);
    assert.deepEqual(titles(svg), expected);
    assert.match(svg, new RegExp(`${current.reduce((n, d) => n + d.count, 0).toLocaleString('en-US')} contributions`));
    assert.ok(svg.startsWith('<svg') && svg.trimEnd().endsWith('</svg>'));
  }
  assert.notEqual(renderDashboard({ 2026: current }, 'light'), renderDashboard({ 2026: current }, 'dark'));
});

test('README: only the marked section is replaced', () => {
  const original = `prefix\n${START}\nold\n${END}\nsuffix`;
  const updated = replaceSection(original, dashboardSection());
  assert.ok(updated.startsWith(`prefix\n${START}`));
  assert.ok(updated.endsWith(`${END}\nsuffix`));
  assert.ok(updated.includes('assets/work-contributions-dashboard-dark.svg'));
  assert.equal(replaceSection('untouched', 'x'), null);
  assert.throws(() => replaceSection(START, 'x'));
  assert.throws(() => replaceSection(`${END}${START}`, 'x'));
});

test('buildOutputs covers every year and fails closed', async () => {
  const calls = [];
  const fetcher = async (_u, { start, end }) => { calls.push(start); return range(start, end, fixture((Date.parse(end) - Date.parse(start)) / DAY + 1, end)); };
  const out = await buildOutputs('example', 2025, TODAY, fetcher);
  assert.deepEqual(calls, ['2025-01-01', '2026-01-01']);
  assert.deepEqual(Object.keys(out).sort(), ['work-contributions-dashboard-dark.svg', 'work-contributions-dashboard-light.svg']);
  await assert.rejects(buildOutputs('example', 2025, TODAY, async () => { throw new Error('bad calendar'); }), /bad calendar/);
  await assert.rejects(buildOutputs('example', 2007, TODAY, fetcher));
});

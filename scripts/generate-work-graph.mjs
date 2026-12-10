#!/usr/bin/env node
// Render a public GitHub contribution calendar as a minimal SVG card.
// Zero dependencies; requires Node 18+.
import { readFile, writeFile, rename, mkdir } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const DAY_MS = 86_400_000;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const fmt = (n) => n.toLocaleString('en-US');

// ---- date helpers (all UTC, ISO strings as the interchange format) ----------
const toDate = (iso) => new Date(`${iso}T00:00:00Z`);
const iso = (d) => d.toISOString().slice(0, 10);
const addDays = (d, n) => new Date(d.getTime() + n * DAY_MS);
const diffDays = (a, b) => Math.round((a.getTime() - b.getTime()) / DAY_MS);
const sundayOnOrBefore = (d) => addDays(d, -d.getUTCDay());

// ---- parsing ----------------------------------------------------------------
const attrs = (s) => Object.fromEntries([...s.matchAll(/([\w-]+)="([^"]*)"/g)].map((m) => [m[1], m[2]]));
const stripTags = (s) => s.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();

/**
 * Parse GitHub's contributions HTML into [{date, count, level}] sorted by date.
 * With start/end the calendar must cover that exact range; otherwise it must
 * look like a complete, fresh rolling year. Refuses to publish partial data.
 */
export function parseCalendar(html, today = iso(new Date()), { start, end } = {}) {
  const cells = new Map();
  for (const m of html.matchAll(/<td\b([^>]*)>/g)) {
    const a = attrs(m[1]);
    if (!(a['data-date'] && a['data-level'] && a.id)) continue;
    const level = Number(a['data-level']);
    const d = /^\d{4}-\d\d-\d\d$/.test(a['data-date']) ? new Date(`${a['data-date']}T00:00:00Z`) : null;
    if (!d || Number.isNaN(d.getTime()) || iso(d) !== a['data-date']) throw new Error('Invalid calendar date');
    if (cells.has(a.id) || !Number.isInteger(level) || level < 0 || level > 4) {
      throw new Error('Invalid or duplicate calendar cell');
    }
    cells.set(a.id, { date: a['data-date'], level });
  }
  const tips = new Map();
  for (const m of html.matchAll(/<tool-tip\b([^>]*)>([\s\S]*?)<\/tool-tip>/g)) {
    const a = attrs(m[1]);
    if (a.for) tips.set(a.for, stripTags(m[2]));
  }
  const days = [];
  for (const [id, { date, level }] of cells) {
    const match = /^(No|[\d,]+)\s+contributions?\b/i.exec(tips.get(id) ?? '');
    if (!match) throw new Error(`Missing or unrecognized count for ${date}`);
    const count = match[1].toLowerCase() === 'no' ? 0 : Number(match[1].replace(/,/g, ''));
    if ((count === 0) !== (level === 0)) throw new Error(`Inconsistent count and level for ${date}`);
    days.push({ date, count, level });
  }
  days.sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));

  if (start && end) {
    if (start > end || end > today) throw new Error('Invalid requested calendar range');
    if (new Set(days.map((d) => d.date)).size !== days.length) throw new Error('Duplicate calendar dates');
    const inRange = days.filter((d) => d.date >= start && d.date <= end);
    const expected = diffDays(toDate(end), toDate(start)) + 1;
    const complete = inRange.length === expected &&
      inRange.every((d, i) => d.date === iso(addDays(toDate(start), i)));
    if (!complete) throw new Error(`Incomplete calendar for ${start} through ${end}`);
    return inRange;
  }
  if (days.length < 364 || days.length > 372) throw new Error(`Unexpected calendar length: ${days.length}`);
  for (let i = 1; i < days.length; i++) {
    if (diffDays(toDate(days[i].date), toDate(days[i - 1].date)) !== 1) {
      throw new Error('Calendar contains missing or duplicate dates');
    }
  }
  if (Math.abs(diffDays(toDate(today), toDate(days.at(-1).date))) > 2) {
    throw new Error('Calendar is stale or unexpectedly dated');
  }
  return days;
}

export async function fetchCalendar(username, { start, end, today } = {}) {
  if (!/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$/.test(username ?? '')) {
    throw new Error('Set WORK_GITHUB_USERNAME to a valid GitHub username');
  }
  const url = new URL(`https://github.com/users/${username}/contributions`);
  if (start && end) {
    url.searchParams.set('from', start);
    url.searchParams.set('to', end);
  }
  // No authorization header or cookies: only publicly visible activity is read.
  const res = await fetch(url, {
    headers: { 'User-Agent': 'PersonalContributionGraph/2.0', Accept: 'text/html', 'Accept-Language': 'en-US,en;q=0.9' },
    signal: AbortSignal.timeout(30_000),
  });
  const dest = new URL(res.url);
  if (!res.ok) throw new Error(`GitHub responded with ${res.status}`);
  if (dest.protocol !== 'https:' || dest.hostname !== 'github.com' || dest.pathname.toLowerCase() !== url.pathname.toLowerCase()) {
    throw new Error('Unexpected redirect; check username and profile visibility');
  }
  if (Number(res.headers.get('content-length') || 0) > 5_000_000) throw new Error('Unexpectedly large calendar response');
  const body = await res.text();
  if (body.length > 5_000_000) throw new Error('Unexpectedly large calendar response');
  return parseCalendar(body, today, { start, end });
}

// ---- rendering --------------------------------------------------------------
// Heatmap palettes match GitHub's own, so the card feels native in both themes.
export const THEMES = {
  dark: {
    bg: '#0d1117', text: '#e6edf3', muted: '#8b949e', border: '#30363d', rule: '#21262d',
    levels: ['#161b22', '#0e4429', '#006d32', '#26a641', '#39d353'],
  },
  light: {
    bg: '#ffffff', text: '#1f2328', muted: '#656d76', border: '#d1d9e0', rule: '#e6e9ed',
    levels: ['#ebedf0', '#9be9a8', '#40c463', '#30a14e', '#216e39'],
  },
};
const FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif";
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const sum = (days) => days.reduce((n, d) => n + d.count, 0);

/** yearData: { [year]: days[] }. Newest year first. */
export function renderDashboard(yearData, theme) {
  const t = THEMES[theme];
  const years = Object.keys(yearData).map(Number).sort((a, b) => b - a);
  if (!years.length) throw new Error('No yearly contribution data');

  const W = 900, pad = 32, cell = 11, step = 14, left = pad + 36;
  const gridH = 7 * step - (step - cell);
  const blockH = 20 + 26 + gridH; // title + month labels + grid
  const headerH = 84, gap = 44, footerH = 58;
  const H = headerH + years.length * blockH + (years.length - 1) * gap + footerH;

  const desc = years.map((y) => `${y}: ${fmt(sum(yearData[y]))} publicly visible contributions`).join('; ');
  const s = [
    `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="title desc">`,
    '<title id="title">Professional GitHub activity</title>',
    `<desc id="desc">${esc(desc)}.</desc>`,
    `<rect x=".5" y=".5" width="${W - 1}" height="${H - 1}" rx="10" fill="${t.bg}" stroke="${t.border}"/>`,
    `<g font-family="${FONT}" fill="${t.text}">`,
    `<text x="${pad}" y="46" font-size="18" font-weight="600" letter-spacing="-.2">Professional activity</text>`,
    `<text x="${pad}" y="68" font-size="13" fill="${t.muted}">Most of my day-to-day engineering work happens on a separate work account.</text>`,
  ];

  let y = headerH;
  years.forEach((year, index) => {
    const days = yearData[year];
    if (index) s.push(`<path d="M${pad} ${y - gap / 2}H${W - pad}" stroke="${t.rule}"/>`);
    s.push(
      `<text x="${pad}" y="${y + 14}" font-size="14" font-weight="600">${year}` +
      `<tspan dx="10" font-weight="400" fill="${t.muted}">${fmt(sum(days))} contributions</tspan></text>`,
    );
    const top = y + 46;
    const sunday = sundayOnOrBefore(new Date(Date.UTC(year, 0, 1)));
    let lastCol = -9;
    for (let m = 0; m < 12; m++) {
      const col = Math.floor(diffDays(new Date(Date.UTC(year, m, 1)), sunday) / 7);
      if (m === 0 || col - lastCol >= 4) {
        s.push(`<text x="${left + col * step}" y="${top - 8}" font-size="10" fill="${t.muted}">${MONTHS[m]}</text>`);
        lastCol = col;
      }
    }
    [[1, 'Mon'], [3, 'Wed'], [5, 'Fri']].forEach(([row, label]) =>
      s.push(`<text x="${pad}" y="${top + row * step + 9}" font-size="10" fill="${t.muted}">${label}</text>`));
    for (const d of days) {
      const offset = diffDays(toDate(d.date), sunday);
      const col = Math.floor(offset / 7), row = offset % 7;
      s.push(
        `<rect x="${left + col * step}" y="${top + row * step}" width="${cell}" height="${cell}" rx="2.5" fill="${t.levels[d.level]}">` +
        `<title>${d.date}: ${fmt(d.count)} contributions</title></rect>`,
      );
    }
    y += blockH + gap;
  });

  const fy = H - 26;
  const lx = W - pad - (5 * step + 62);
  s.push(`<text x="${pad}" y="${fy + 9}" font-size="11" fill="${t.muted}">Public activity from my work account · Updated daily</text>`);
  s.push(`<text x="${lx}" y="${fy + 9}" font-size="10" fill="${t.muted}">Less</text>`);
  t.levels.forEach((c, i) =>
    s.push(`<rect x="${lx + 30 + i * step}" y="${fy}" width="${cell}" height="${cell}" rx="2.5" fill="${c}"/>`));
  s.push(`<text x="${lx + 30 + 5 * step + 3}" y="${fy + 9}" font-size="10" fill="${t.muted}">More</text>`);
  s.push('</g></svg>\n');
  return s.join('\n');
}

// ---- README -----------------------------------------------------------------
export const START = '<!-- WORK-CONTRIBUTIONS:START -->';
export const END = '<!-- WORK-CONTRIBUTIONS:END -->';

export const dashboardSection = (prefix = 'assets/') => `<picture>
  <source media="(prefers-color-scheme: dark)" srcset="${prefix}work-contributions-dashboard-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="${prefix}work-contributions-dashboard-light.svg">
  <img alt="Professional GitHub activity by year" src="${prefix}work-contributions-dashboard-light.svg">
</picture>`;

/** Returns the README with the managed block replaced, or null if it has no markers. */
export function replaceSection(original, content) {
  const hasStart = original.includes(START), hasEnd = original.includes(END);
  if (!hasStart && !hasEnd) return null;
  const count = (needle) => original.split(needle).length - 1;
  if (count(START) !== 1 || count(END) !== 1 || original.indexOf(START) > original.indexOf(END)) {
    throw new Error('README must contain exactly one correctly ordered marker pair');
  }
  const [before, rest] = original.split(START);
  const after = rest.split(END)[1];
  return `${before}${START}\n\n${content}\n\n${END}${after}`;
}

// ---- orchestration ----------------------------------------------------------
export async function buildOutputs(username, startYear, today, fetcher = fetchCalendar) {
  const thisYear = Number(today.slice(0, 4));
  if (!(startYear >= 2008 && startYear <= thisYear)) {
    throw new Error('Start year must be between 2008 and the current year');
  }
  const yearData = {};
  for (let year = startYear; year <= thisYear; year++) {
    const end = today < `${year}-12-31` ? today : `${year}-12-31`;
    const days = await fetcher(username, { start: `${year}-01-01`, end, today });
    yearData[year] = days;
    console.log(`${year}: ${days.length} days, ${fmt(sum(days))} contributions.`);
  }
  return Object.fromEntries(Object.keys(THEMES).map((theme) =>
    [`work-contributions-dashboard-${theme}.svg`, renderDashboard(yearData, theme)]));
}

async function writeAtomic(target, content) {
  await mkdir(path.dirname(target), { recursive: true });
  const tmp = `${target}.tmp`;
  await writeFile(tmp, content, 'utf8');
  await rename(tmp, target);
}

function parseArgs(argv) {
  const opts = { username: process.env.WORK_GITHUB_USERNAME, startYear: Number(process.env.WORK_GRAPH_START_YEAR || 2025), output: 'assets', readme: 'README.md' };
  const rest = [...argv];
  while (rest.length) {
    const a = rest.shift();
    if (a === '--start-year') opts.startYear = Number(rest.shift());
    else if (a === '--output') opts.output = rest.shift();
    else if (a === '--readme') opts.readme = rest.shift();
    else if (!a.startsWith('--')) opts.username = a;
    else throw new Error(`Unknown option ${a}`);
  }
  return opts;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const today = iso(new Date());
  // Validate the README markers and fetch every range before touching any file.
  let original = null, replacement = null;
  if (existsSync(opts.readme)) {
    original = await readFile(opts.readme, 'utf8');
    replacement = replaceSection(original, dashboardSection());
  }
  const outputs = await buildOutputs(opts.username, opts.startYear, today);
  for (const [name, content] of Object.entries(outputs)) await writeAtomic(path.join(opts.output, name), content);
  if (replacement !== null && replacement !== original) await writeAtomic(opts.readme, replacement);
  console.log('Graph images generated successfully.');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((err) => { console.error(`Error: ${err.message}`); process.exit(1); });
}

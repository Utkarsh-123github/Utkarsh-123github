#!/usr/bin/env python3
"""Render a public GitHub contribution calendar; Python standard library only."""
import argparse
import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
import re
from urllib.request import Request, urlopen
from urllib.parse import urlsplit, urlencode
from xml.sax.saxutils import escape

@dataclass(frozen=True)
class Day:
    date: date
    count: int
    level: int

class CalendarParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cells = {}
        self.tips = {}
        self.tip = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'td' and {'data-date', 'data-level', 'id'} <= a.keys():
            key = a['id']
            day = date.fromisoformat(a['data-date'])
            level = int(a['data-level'])
            if key in self.cells or level not in range(5):
                raise ValueError('Invalid or duplicate calendar cell')
            self.cells[key] = (day, level)
        elif tag == 'tool-tip' and a.get('for'):
            self.tip = a['for']
            self.parts = []

    def handle_data(self, data):
        if self.tip is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == 'tool-tip' and self.tip is not None:
            self.tips[self.tip] = ' '.join(self.parts).strip()
            self.tip = None


def parse_calendar(html, today=None, *, start=None, end=None):
    today = today or datetime.now(timezone.utc).date()
    p = CalendarParser()
    p.feed(html)
    p.close()
    days = []
    for key, (day, level) in p.cells.items():
        tip = p.tips.get(key, '')
        match = re.match(r'^(No|[\d,]+)\s+contributions?\b', tip, re.I)
        if not match:
            raise ValueError(f'Missing or unrecognized count for {day}')
        token = match[1]
        count = 0 if token.lower() == 'no' else int(token.replace(',', ''))
        if (count == 0) != (level == 0):
            raise ValueError(f'Inconsistent count and level for {day}')
        days.append(Day(day, count, level))
    days.sort(key=lambda d: d.date)
    # Validate explicit date ranges independently of the rolling calendar.
    if start is not None and end is not None:
        if start > end or end > today:
            raise ValueError('Invalid requested calendar range')
        if len({d.date for d in days}) != len(days):
            raise ValueError('Duplicate calendar dates')
        days = [d for d in days if start <= d.date <= end]
        expected = [start + timedelta(days=i) for i in range((end-start).days+1)]
        if [d.date for d in days] != expected:
            raise ValueError(f'Incomplete calendar for {start} through {end}')
        return days
    # Refuse partial, stale, or unexpected calendars instead of publishing zeros.
    if not 364 <= len(days) <= 372:
        raise ValueError(f'Unexpected calendar length: {len(days)}')
    if any(b.date - a.date != timedelta(days=1) for a, b in zip(days, days[1:])):
        raise ValueError('Calendar contains missing or duplicate dates')
    if abs((today - days[-1].date).days) > 2:
        raise ValueError('Calendar is stale or unexpectedly dated')
    return days


def fetch_calendar(username, *, start=None, end=None, today=None):
    if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?', username):
        raise ValueError('Set WORK_GITHUB_USERNAME to a valid GitHub username')
    url = f'https://github.com/users/{username}/contributions'
    if start is not None and end is not None:
        url += '?' + urlencode({'from': start.isoformat(), 'to': end.isoformat()})
    req = Request(url, headers={'User-Agent': 'PersonalContributionGraph/1.0',
                                'Accept': 'text/html', 'Accept-Language': 'en-US,en;q=0.9'})
    # No authorization header, cookies, or work credentials are sent.
    with urlopen(req, timeout=30) as response:
        destination = urlsplit(response.geturl())
        if destination.scheme != 'https' or destination.hostname != 'github.com' or destination.path.lower() != urlsplit(url).path.lower():
            raise ValueError('Unexpected redirect; check username and profile visibility')
        raw = response.read(5_000_001)
        if len(raw) > 5_000_000:
            raise ValueError('Unexpectedly large calendar response')
        return parse_calendar(raw.decode('utf-8'), today, start=start, end=end)

THEMES = {
    'light': ('#ffffff', '#1f2328', '#59636e', '#d1d9e0', ('#ebedf0', '#9be9a8', '#40c463', '#30a14e', '#216e39')),
    'dark': ('#0d1117', '#e6edf3', '#9198a1', '#30363d', ('#161b22', '#0e4429', '#006d32', '#26a641', '#39d353')),
}


def render(days, theme, *, year=None):
    bg, fg, muted, border, colors = THEMES[theme]
    first = days[0].date
    sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    last_display = date(year, 12, 31) if year else days[-1].date
    cols = (last_display - sunday).days // 7 + 1
    step, left, top = 13, 48, 79
    width = left + cols * step + 19
    height = 205
    total = sum(d.count for d in days)
    dates = f'{first:%b %d, %Y} – {days[-1].date:%b %d, %Y}'
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
         f'<title id="title">Professional GitHub contributions</title>',
         f'<desc id="desc">{total:,} publicly visible contributions, {escape(dates)}.</desc>',
         f'<rect x="0.5" y="0.5" width="{width-1}" height="{height-1}" rx="9" fill="{bg}" stroke="{border}"/>',
         f'<g font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif" fill="{fg}">',
         f'<text x="16" y="25" font-size="15" font-weight="600">{total:,} professional contributions</text>',
         f'<text x="16" y="43" font-size="11" fill="{muted}">{escape(dates)} · Publicly visible activity</text>']
    last_label = -4
    for i in range((last_display-first).days+1):
        d = first + timedelta(days=i)
        col = (d - sunday).days // 7
        if (d == first or d.day == 1) and col - last_label >= 3 and col <= cols - 2:
            s.append(f'<text x="{left+col*step}" y="69" font-size="10" fill="{muted}">{calendar.month_abbr[d.month]}</text>')
            last_label = col
    for row, label in [(1,'Mon'), (3,'Wed'), (5,'Fri')]:
        s.append(f'<text x="16" y="{top+row*step+9}" font-size="10" fill="{muted}">{label}</text>')
    for d in days:
        offset = (d.date - sunday).days
        col, row = divmod(offset, 7)
        s.append(f'<rect x="{left+col*step}" y="{top+row*step}" width="10" height="10" rx="2" fill="{colors[d.level]}" stroke="{border}" stroke-opacity="0.35"><title>{d.date.isoformat()}: {d.count:,} contributions</title></rect>')
    lx = width - 145
    s.append(f'<text x="{lx}" y="186" font-size="10" fill="{muted}">Less</text>')
    for i, color in enumerate(colors):
        s.append(f'<rect x="{lx+28+i*13}" y="177" width="10" height="10" rx="2" fill="{color}" stroke="{border}" stroke-opacity="0.35"/>')
    s.append(f'<text x="{lx+96}" y="186" font-size="10" fill="{muted}">More</text>')
    s.append('</g></svg>\n')
    return '\n'.join(s)


START = '<!-- WORK-CONTRIBUTIONS:START -->'
END = '<!-- WORK-CONTRIBUTIONS:END -->'


def picture(name, alt, prefix='assets/'):
    return f'''<picture>
  <source media="(prefers-color-scheme: dark)" srcset="{prefix}{name}-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="{prefix}{name}-light.svg">
  <img alt="{alt}" src="{prefix}{name}-light.svg">
</picture>'''


# A single SVG gives GitHub README a true dashboard layout without custom HTML/CSS.
# All year charts retain the same dates, counts, levels and heatmap palette as render().
DASHBOARD_THEMES = {
    'dark': dict(bg='#0b111c', panel='#111c29', inner='#0b111b', text='#e6edf3', muted='#a5afbf', border='#303d50', green='#44e2ad', purple='#b1a0ff', green_bg='#12332f', purple_bg='#24213b'),
    'light': dict(bg='#f7fafc', panel='#ffffff', inner='#ffffff', text='#1f2328', muted='#59636e', border='#d1d9e0', green='#087f5b', purple='#6750b5', green_bg='#e5f7ef', purple_bg='#f0edff'),
}


def render_dashboard(year_data, theme, *, layout="full", current_year=None):
    t = DASHBOARD_THEMES[theme]
    years = sorted(year_data, reverse=True)
    if not years:
        raise ValueError('No yearly contribution data')
    if layout not in ('full', 'current', 'card'):
        raise ValueError('Unknown dashboard layout')
    if layout != 'full' and len(years) != 1:
        raise ValueError('A standalone card requires exactly one year')
    current_year = years[0] if current_year is None else current_year
    w, card_h, gap = 900, 244, 16
    y = 102 if layout != 'card' else 2
    positions = []
    for index, year in enumerate(years):
        if index == 1:
            y += 40
        positions.append(y)
        y += card_h + gap
    h = y + 36 if layout == "full" else positions[-1] + card_h + (16 if layout == "current" else 2)
    colors = THEMES[theme][4]
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="title desc">',
         '<title id="title">Professional GitHub Activity</title>',
         '<desc id="desc">' + escape('; '.join(f'{year}: {sum(d.count for d in year_data[year]):,} publicly visible contributions' for year in years)) + '.</desc>',
         f'<defs><linearGradient id="outer" x1="0" y1="0" x2="1" y2="1"><stop stop-color="{t["bg"]}"/><stop offset="1" stop-color="{t["purple_bg"]}" stop-opacity="0.85"/></linearGradient></defs>',
         f'<g font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,sans-serif" fill="{t["text"]}">']
    if layout != 'card':
        s += [f'<rect x="1" y="1" width="898" height="{h-2}" rx="18" fill="url(#outer)" stroke="{t["border"]}"/>',
         f'<rect x="25" y="23" width="46" height="46" rx="12" fill="{t["green_bg"]}" stroke="{t["green"]}" stroke-opacity=".5"/>',
         f'<path d="M42 38l-8 8 8 8m13-16 8 8-8 8m-5-18-5 20" fill="none" stroke="{t["green"]}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>',
         f'<path d="M83 24v49" stroke="{t["green"]}" stroke-width="2"/>',
         f'<text x="97" y="43" font-size="25" font-weight="700">Professional GitHub <tspan fill="{t["green"]}">Activity</tspan></text>',
         f'<text x="97" y="64" font-size="13" fill="{t["muted"]}">Most of my day-to-day engineering work takes place on a separate</text>',
         f'<text x="97" y="81" font-size="13" fill="{t["muted"]}">professional GitHub account.</text>',
         f'<g transform="translate(805 24)" stroke="{t["green"]}" fill="none" stroke-width="1.8" opacity=".8"><rect x="0" y="0" width="49" height="32" rx="4"/><path d="M-7 38h63l-5 4H-2zM19 10l-6 6 6 6m12-12 6 6-6 6m-5-14-3 16" stroke-linejoin="round"/></g>']
    for index, (year, cy) in enumerate(zip(years, positions)):
        days = year_data[year]
        current = year == current_year
        accent = t['green'] if current else t['purple']
        soft = t['green_bg'] if current else t['purple_bg']
        if index == 1:
            sy = cy - 25
            s += [f'<rect x="25" y="{sy-16}" width="26" height="26" rx="7" fill="{soft}"/>',
                  f'<path d="M31 {sy-7}l7-4 7 4-7 4zM31 {sy-2}l7 4 7-4M31 {sy+3}l7 4 7-4" stroke="{accent}" stroke-width="1.5" fill="none" stroke-linejoin="round"/>',
                  f'<text x="61" y="{sy+4}" font-size="19" font-weight="650">Previous years</text>',
                  f'<path d="M211 {sy-2}H875" stroke="{t["border"]}"/>']
        total = sum(d.count for d in days)
        label = f'{total:,} contributions'
        pill_w = max(142, len(label)*7+30)
        px = 860-pill_w
        s += [f'<rect x="25" y="{cy}" width="850" height="{card_h}" rx="14" fill="{t["panel"]}" stroke="{accent}" stroke-opacity=".70" stroke-width="1.2"/>',
              f'<rect x="42" y="{cy+13}" width="29" height="29" rx="7" fill="{soft}" stroke="{accent}" stroke-opacity=".4"/>',
              f'<g stroke="{accent}" stroke-width="1.6" fill="none" stroke-linecap="round"><rect x="49" y="{cy+20}" width="15" height="15" rx="2"/><path d="M49 {cy+25}h15M53 {cy+18}v4m7-4v4m-7 8h1m4 0h1m-6 3h1m4 0h1"/></g>',
              f'<text x="81" y="{cy+33}" font-size="19" font-weight="650">{year} — {"Current year" if current else "Contributions"}</text>',
              f'<rect x="{px}" y="{cy+14}" width="{pill_w}" height="27" rx="13.5" fill="{soft}" stroke="{accent}" stroke-opacity=".6"/>',
              f'<circle cx="{px+13}" cy="{cy+27.5}" r="4" fill="{accent}"/>',
              f'<text x="{px+24}" y="{cy+32}" font-size="12" font-weight="600">{label}</text>',
              f'<rect x="42" y="{cy+49}" width="816" height="181" rx="12" fill="{t["inner"]}" stroke="{t["border"]}"/>',
              f'<text x="63" y="{cy+70}" font-size="15" font-weight="600">{total:,} professional contributions</text>',
              f'<text x="63" y="{cy+87}" font-size="11" fill="{t["muted"]}">{days[0].date:%b %d, %Y} – {days[-1].date:%b %d, %Y} · Publicly visible activity</text>']
        # Identical square size, spacing, palette and actual dates for every year.
        left, top, step = 104, cy+112, 13
        first = date(year,1,1)
        sunday = first - timedelta(days=(first.weekday()+1)%7)
        for month in range(1,13):
            col = (date(year,month,1)-sunday).days//7
            s.append(f'<text x="{left+col*step}" y="{top-7}" font-size="10" fill="{t["muted"]}">{calendar.month_abbr[month]}</text>')
        for row, label in [(1,'Mon'),(3,'Wed'),(5,'Fri')]:
            s.append(f'<text x="63" y="{top+row*step+9}" font-size="10" fill="{t["muted"]}">{label}</text>')
        for day in days:
            col, row = divmod((day.date-sunday).days,7)
            s.append(f'<rect x="{left+col*step}" y="{top+row*step}" width="10" height="10" rx="2" fill="{colors[day.level]}" stroke="{t["border"]}" stroke-opacity=".35"><title>{day.date.isoformat()}: {day.count:,} contributions</title></rect>')
        lx, ly = 710, cy+219
        s.append(f'<text x="{lx-33}" y="{ly}" font-size="10" fill="{t["muted"]}">Less</text>')
        for i, color in enumerate(colors):
            s.append(f'<rect x="{lx+i*13}" y="{ly-9}" width="10" height="10" rx="2" fill="{color}" stroke="{t["border"]}" stroke-opacity=".35"/>')
        s.append(f'<text x="{lx+69}" y="{ly}" font-size="10" fill="{t["muted"]}">More</text>')
    if layout == "full":
        s += [f'<circle cx="34" cy="{h-24}" r="7" fill="none" stroke="{t["muted"]}"/>',
          f'<text x="34" y="{h-20}" text-anchor="middle" font-size="11" font-weight="600" fill="{t["muted"]}">i</text>',
          f'<text x="48" y="{h-20}" font-size="11" fill="{t["muted"]}">Source: publicly visible work-account activity · Refreshed daily.</text>']
    s.append('</g></svg>\n')
    return '\n'.join(s)


def dashboard_section(prefix='assets/'):
    return picture('work-contributions-dashboard', 'Professional GitHub activity by year', prefix)


def year_section(years, prefix='assets/'):
    years = sorted(years, reverse=True)
    newest = years[0]
    lines = [
        f'### {newest} — Current year', '',
        picture(f'work-contributions-{newest}', f'{newest} professional GitHub contributions', prefix), '',
    ]
    if len(years) > 1:
        lines += ['### Previous years', '']
        for year in years[1:]:
            lines += [
                '<details>',
                f'<summary><h3>{year} — View contributions</h3></summary>',
                '', '<br>', '',
                picture(f'work-contributions-{year}', f'{year} professional GitHub contributions', prefix),
                '', '</details>', '', '<br>', '',
            ]
    lines += ['<sub>Source: publicly visible work-account activity · Refreshed daily.</sub>']
    return '\n'.join(lines)


def premium_year_section(years, prefix='assets/'):
    years = sorted(years, reverse=True)
    newest = years[0]
    lines = [picture('work-contributions-current-card',
                     f'{newest} — Current year professional GitHub activity', prefix), '']
    if len(years) > 1:
        lines += ['### Previous years', '']
        for year in years[1:]:
            lines += [
                '<details>',
                f'<summary><h3>{year} — View contributions</h3></summary>',
                '',
                picture(f'work-contributions-{year}-card',
                        f'{year} professional GitHub contribution card', prefix),
                '', '</details>', '',
            ]
    lines += ['<sub>Source: publicly visible work-account activity · Refreshed daily.</sub>']
    return '\n'.join(lines)


def replace_section(original, content):
    if START not in original and END not in original:
        return None
    if original.count(START) != 1 or original.count(END) != 1 or original.index(START) > original.index(END):
        raise ValueError('README must contain exactly one correctly ordered marker pair')
    before, rest = original.split(START, 1)
    _, after = rest.split(END, 1)
    return before + START + '\n\n' + content + '\n\n' + END + after


def build_outputs(username, start_year, today):
    if not 2008 <= start_year <= today.year:
        raise ValueError('Start year must be between 2008 and the current year')
    rolling = fetch_calendar(username, today=today)
    outputs = {f'work-contributions-{theme}.svg': render(rolling, theme) for theme in THEMES}
    years = range(start_year, today.year+1)
    year_data = {}
    for year in years:
        start = date(year, 1, 1)
        end = min(date(year, 12, 31), today)
        days = fetch_calendar(username, start=start, end=end, today=today)
        year_data[year] = days
        for theme in THEMES:
            outputs[f'work-contributions-{year}-{theme}.svg'] = render(days, theme, year=year)
        print(f'{year}: {len(days)} days, {sum(d.count for d in days):,} contributions.')
    for theme in THEMES:
        outputs[f'work-contributions-dashboard-{theme}.svg'] = render_dashboard(year_data, theme)
        outputs[f'work-contributions-current-card-{theme}.svg'] = render_dashboard(
            {today.year: year_data[today.year]}, theme, layout='current', current_year=today.year)
        for year in years:
            outputs[f'work-contributions-{year}-card-{theme}.svg'] = render_dashboard(
                {year: year_data[year]}, theme, layout='card', current_year=today.year)
    outputs['work-contributions-history.md'] = premium_year_section(years, prefix='./') + '\n'
    return outputs


def write_atomic(target, content):
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + '.tmp')
    tmp.write_text(content, encoding='utf-8')
    tmp.replace(target)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('username')
    p.add_argument('--start-year', type=int, default=2025)
    p.add_argument('--output', type=Path, default=Path('assets'))
    p.add_argument('--readme', type=Path, default=Path('README.md'))
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--collapsible', action='store_true', help='Use premium expandable cards (the default)')
    mode.add_argument('--dashboard', action='store_true', help='Use the original single, non-expandable SVG')
    mode.add_argument('--classic', action='store_true', help='Use the original plain expandable graphs')
    args = p.parse_args()
    today = datetime.now(timezone.utc).date()
    # Validate README markers and fetch every range before touching any files.
    replacement = None
    if args.readme.is_file():
        original = args.readme.read_bytes().decode('utf-8')
        if 2008 <= args.start_year <= today.year:
            years = range(args.start_year, today.year + 1)
            section = dashboard_section() if args.dashboard else year_section(years) if args.classic else premium_year_section(years)
            replacement = replace_section(original, section)
    outputs = build_outputs(args.username, args.start_year, today)
    for name, content in outputs.items():
        write_atomic(args.output / name, content)
    if replacement is not None and replacement != original:
        write_atomic(args.readme, replacement)
    print('Graph images and history generated successfully.')

if __name__ == '__main__':
    main()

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


# A single SVG gives the GitHub README a clean stacked layout without custom HTML/CSS.
# Intentionally minimal: one hairline frame, type hierarchy, and the heatmap itself.
DASHBOARD_THEMES = {
    'dark': dict(bg='#0d1117', text='#e6edf3', muted='#8b949e', border='#30363d', rule='#21262d'),
    'light': dict(bg='#ffffff', text='#1f2328', muted='#656d76', border='#d1d9e0', rule='#e6e9ed'),
}
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"


def render_dashboard(year_data, theme):
    t = DASHBOARD_THEMES[theme]
    colors = THEMES[theme][4]
    years = sorted(year_data, reverse=True)
    if not years:
        raise ValueError('No yearly contribution data')
    w, pad = 900, 32
    cell, step, left = 11, 14, 32 + 36          # square size, pitch, heatmap x
    grid_h = 7 * step - (step - cell)
    block_h = 20 + 26 + grid_h                   # title + month labels + grid
    header_h, gap = 84, 44
    footer_h = 58
    h = header_h + len(years) * block_h + (len(years) - 1) * gap + footer_h
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="title desc">',
         '<title id="title">Professional GitHub activity</title>',
         '<desc id="desc">' + escape('; '.join(f'{year}: {sum(d.count for d in year_data[year]):,} publicly visible contributions' for year in years)) + '.</desc>',
         f'<rect x=".5" y=".5" width="{w-1}" height="{h-1}" rx="10" fill="{t["bg"]}" stroke="{t["border"]}"/>',
         f'<g font-family="{FONT}" fill="{t["text"]}">',
         f'<text x="{pad}" y="46" font-size="18" font-weight="600" letter-spacing="-.2">Professional activity</text>',
         f'<text x="{pad}" y="68" font-size="13" fill="{t["muted"]}">Most of my day-to-day engineering work happens on a separate work account.</text>']
    y = header_h
    for index, year in enumerate(years):
        days = year_data[year]
        total = sum(d.count for d in days)
        if index:
            s.append(f'<path d="M{pad} {y-gap/2}H{w-pad}" stroke="{t["rule"]}"/>')
        s.append(f'<text x="{pad}" y="{y+14}" font-size="14" font-weight="600">{year}'
                 f'<tspan dx="10" font-weight="400" fill="{t["muted"]}">{total:,} contributions</tspan></text>')
        top = y + 46
        first = date(year, 1, 1)
        sunday = first - timedelta(days=(first.weekday() + 1) % 7)
        last_col = -9
        for month in range(1, 13):
            col = (date(year, month, 1) - sunday).days // 7
            if month == 1 or col - last_col >= 4:
                s.append(f'<text x="{left+col*step}" y="{top-8}" font-size="10" fill="{t["muted"]}">{calendar.month_abbr[month]}</text>')
                last_col = col
        for row, label in [(1, 'Mon'), (3, 'Wed'), (5, 'Fri')]:
            s.append(f'<text x="{pad}" y="{top+row*step+9}" font-size="10" fill="{t["muted"]}">{label}</text>')
        for day in days:
            col, row = divmod((day.date - sunday).days, 7)
            s.append(f'<rect x="{left+col*step}" y="{top+row*step}" width="{cell}" height="{cell}" rx="2.5" fill="{colors[day.level]}"><title>{day.date.isoformat()}: {day.count:,} contributions</title></rect>')
        y += block_h + gap
    fy = h - 26
    s.append(f'<text x="{pad}" y="{fy+9}" font-size="11" fill="{t["muted"]}">Public activity from my work account · Updated daily</text>')
    lx = w - pad - (5 * step + 62)
    s.append(f'<text x="{lx}" y="{fy+9}" font-size="10" fill="{t["muted"]}">Less</text>')
    for i, color in enumerate(colors):
        s.append(f'<rect x="{lx+30+i*step}" y="{fy}" width="{cell}" height="{cell}" rx="2.5" fill="{color}"/>')
    s.append(f'<text x="{lx+30+5*step+3}" y="{fy+9}" font-size="10" fill="{t["muted"]}">More</text>')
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
    outputs['work-contributions-history.md'] = '# Professional GitHub activity\n\n' + year_section(years, prefix='./') + '\n'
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
    p.add_argument('--collapsible', action='store_true', help='Use native expandable year sections instead of the dashboard')
    args = p.parse_args()
    today = datetime.now(timezone.utc).date()
    # Validate README markers and fetch every range before touching any files.
    replacement = None
    if args.readme.is_file():
        original = args.readme.read_bytes().decode('utf-8')
        replacement = replace_section(original, dashboard_section() if not args.collapsible else year_section(range(args.start_year, today.year+1))) if 2008 <= args.start_year <= today.year else None
    outputs = build_outputs(args.username, args.start_year, today)
    for name, content in outputs.items():
        write_atomic(args.output / name, content)
    if replacement is not None and replacement != original:
        write_atomic(args.readme, replacement)
    print('Graph images and history generated successfully.')

if __name__ == '__main__':
    main()

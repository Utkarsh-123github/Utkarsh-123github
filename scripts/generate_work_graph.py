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
from urllib.parse import urlsplit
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


def parse_calendar(html, today=None):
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
    # Refuse partial, stale, or unexpected calendars instead of publishing zeros.
    if not 364 <= len(days) <= 372:
        raise ValueError(f'Unexpected calendar length: {len(days)}')
    if any(b.date - a.date != timedelta(days=1) for a, b in zip(days, days[1:])):
        raise ValueError('Calendar contains missing or duplicate dates')
    if abs((today - days[-1].date).days) > 2:
        raise ValueError('Calendar is stale or unexpectedly dated')
    return days


def fetch_calendar(username):
    if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?', username):
        raise ValueError('Set WORK_GITHUB_USERNAME to a valid GitHub username')
    url = f'https://github.com/users/{username}/contributions'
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
        return parse_calendar(raw.decode('utf-8'))

THEMES = {
    'light': ('#ffffff', '#1f2328', '#59636e', '#d1d9e0', ('#ebedf0', '#9be9a8', '#40c463', '#30a14e', '#216e39')),
    'dark': ('#0d1117', '#e6edf3', '#9198a1', '#30363d', ('#161b22', '#0e4429', '#006d32', '#26a641', '#39d353')),
}


def render(days, theme):
    bg, fg, muted, border, colors = THEMES[theme]
    first = days[0].date
    sunday = first - timedelta(days=(first.weekday() + 1) % 7)
    cols = (days[-1].date - sunday).days // 7 + 1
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
    for d in days:
        col = (d.date - sunday).days // 7
        if (d.date == first or d.date.day == 1) and col - last_label >= 3 and col <= cols - 3:
            s.append(f'<text x="{left+col*step}" y="69" font-size="10" fill="{muted}">{calendar.month_abbr[d.date.month]}</text>')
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


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('username')
    p.add_argument('--output', type=Path, default=Path('assets'))
    args = p.parse_args()
    days = fetch_calendar(args.username)
    images = {theme: render(days, theme) for theme in THEMES}
    args.output.mkdir(parents=True, exist_ok=True)
    for theme, svg in images.items():
        target = args.output / f'work-contributions-{theme}.svg'
        tmp = target.with_suffix('.tmp')
        tmp.write_text(svg, encoding='utf-8')
        tmp.replace(target)
    print(f'Rendered {len(days)} days, {sum(d.count for d in days):,} contributions.')

if __name__ == '__main__':
    main()

import sys
from pathlib import Path
from datetime import date, timedelta
import unittest
import xml.etree.ElementTree as ET
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from generate_work_graph import parse_calendar, render, build_outputs, year_section, replace_section, START, END, render_dashboard, dashboard_section, premium_year_section, DASHBOARD_THEMES, main
from unittest.mock import patch

TODAY = date(2026, 12, 10)

def fixture(n=365, end=TODAY):
    cells, tips = [], []
    for i in range(n):
        d = end - timedelta(days=n-i-1)
        count = 1234 if i == 3 else i % 5
        level = 4 if i == 3 else i % 5
        text = 'No contributions' if count == 0 else f'{count:,} contribution' + ('s' if count != 1 else '')
        cells.append(f'<td id="day-{i}" data-date="{d}" data-level="{level}"></td>')
        tips.append(f'<tool-tip for="day-{i}">{text} on {d}</tool-tip>')
    return ''.join(reversed(cells)) + ''.join(tips)

class GraphTests(unittest.TestCase):
    def test_counts_and_order(self):
        days = parse_calendar(fixture(), TODAY)
        self.assertEqual(len(days), 365)
        self.assertEqual(days[-1].date, TODAY)
        self.assertEqual(days[0].count, 0)
        self.assertEqual(days[1].count, 1)
        self.assertEqual(days[3].count, 1234)
        self.assertEqual(days[3].level, 4)

    def test_both_themes_are_valid_svg(self):
        days = parse_calendar(fixture(), TODAY)
        for theme in ('light', 'dark'):
            xml = ET.fromstring(render(days, theme))
            ns = {'s': 'http://www.w3.org/2000/svg'}
            self.assertEqual(len(xml.findall('.//s:rect/s:title', ns)), 365)
            self.assertIn(f'{sum(d.count for d in days):,}', xml.find('s:desc', ns).text)
        self.assertNotEqual(render(days, 'light'), render(days, 'dark'))

    def test_incomplete(self):
        with self.assertRaises(ValueError):
            parse_calendar(fixture(10), TODAY)

    def test_missing_tooltip(self):
        with self.assertRaises(ValueError):
            parse_calendar(fixture().replace('for="day-3"', 'for="missing"'), TODAY)

    def test_stale(self):
        with self.assertRaises(ValueError):
            parse_calendar(fixture(end=TODAY-timedelta(days=10)), TODAY)

    def test_duplicate_date(self):
        html = fixture().replace(f'data-date="{TODAY}"', f'data-date="{TODAY-timedelta(days=1)}"')
        with self.assertRaises(ValueError):
            parse_calendar(html, TODAY)

    def test_full_leap_year(self):
        start, end = date(2024,1,1), date(2024,12,31)
        days = parse_calendar(fixture(366, end), TODAY, start=start, end=end)
        self.assertEqual(len(days), 366)
        self.assertIn(date(2024,2,29), [d.date for d in days])

    def test_current_year_partial_and_padding(self):
        start = date(TODAY.year,1,1)
        n = (TODAY-start).days+1
        days = parse_calendar(fixture(n+2, TODAY), TODAY, start=start, end=TODAY)
        self.assertEqual(days[0].date, start)
        self.assertEqual(len(days), n)
        self.assertEqual(days[-1].date, TODAY)
        xml = ET.fromstring(render(days, 'light', year=TODAY.year))
        ns = {'s':'http://www.w3.org/2000/svg'}
        self.assertEqual(len(xml.findall('.//s:rect/s:title', ns)), n)

    def test_incomplete_historical_year(self):
        with self.assertRaises(ValueError):
            parse_calendar(fixture(364, date(2025,12,31)), TODAY, start=date(2025,1,1), end=date(2025,12,31))

    def test_duplicate_historical_day(self):
        html = fixture(365, date(2025,12,31)).replace('data-date="2025-12-31"', 'data-date="2025-12-30"')
        with self.assertRaises(ValueError):
            parse_calendar(html, TODAY, start=date(2025,1,1), end=date(2025,12,31))

    def test_readme_only_replaces_marked_section(self):
        original = 'prefix\n' + START + '\nold\n' + END + '\nsuffix'
        content = year_section([2025, 2026])
        updated = replace_section(original, content)
        self.assertTrue(updated.startswith('prefix\n' + START))
        self.assertTrue(updated.endswith(END + '\nsuffix'))
        self.assertIn('2026 — Current year', updated)
        self.assertIn('<details>', updated)
        self.assertIn('work-contributions-2025-dark.svg', updated)
        self.assertIsNone(replace_section('untouched', content))
        with self.assertRaises(ValueError):
            replace_section(START, content)

    def test_build_outputs_all_years(self):
        def mock_fetch(username, *, start=None, end=None, today=None):
            if start is None:
                return parse_calendar(fixture(end=today), today)
            return parse_calendar(fixture((end-start).days+1,end), today, start=start,end=end)
        with patch('generate_work_graph.fetch_calendar', side_effect=mock_fetch) as fetch:
            outputs = build_outputs('example', 2025, TODAY)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(len(outputs), 15)
            self.assertIn('work-contributions-2025-light.svg', outputs)
            self.assertIn('work-contributions-2026-dark.svg', outputs)
            self.assertIn('work-contributions-light.svg', outputs)
            self.assertIn('./work-contributions-2025-card-light.svg', outputs['work-contributions-history.md'])
            self.assertIn('work-contributions-current-card-dark.svg', outputs)
            self.assertIn('work-contributions-2025-card-dark.svg', outputs)
            self.assertIn('work-contributions-2026-card-light.svg', outputs)

    def test_dashboard_retains_real_days_and_totals(self):
        current = parse_calendar(fixture((TODAY-date(2026,1,1)).days+1), TODAY, start=date(2026,1,1), end=TODAY)
        past = parse_calendar(fixture(365,date(2025,12,31)), TODAY, start=date(2025,1,1), end=date(2025,12,31))
        ns = {'s': 'http://www.w3.org/2000/svg'}
        for theme in ('light', 'dark'):
            xml = ET.fromstring(render_dashboard({2026:current,2025:past}, theme))
            tips = [n.text for n in xml.findall('.//s:rect/s:title', ns)]
            self.assertEqual(tips, [f'{d.date.isoformat()}: {d.count:,} contributions' for d in current+past])
            self.assertIn(f'{sum(d.count for d in current):,}', xml.find('s:desc',ns).text)
        self.assertIn('assets/work-contributions-dashboard-dark.svg', dashboard_section())

    def test_premium_cards_preserve_graph_and_typography(self):
        current = parse_calendar(fixture((TODAY-date(2026,1,1)).days+1), TODAY, start=date(2026,1,1), end=TODAY)
        past = parse_calendar(fixture(365,date(2025,12,31)), TODAY, start=date(2025,1,1), end=date(2025,12,31))
        ns = {'s': 'http://www.w3.org/2000/svg'}
        for theme in ('light', 'dark'):
            for year, days, layout, accent in [(2026,current,'current','green'),(2025,past,'card','purple')]:
                xml = ET.fromstring(render_dashboard({year:days}, theme, layout=layout, current_year=2026))
                self.assertEqual([n.text for n in xml.findall('.//s:rect/s:title', ns)], [f'{d.date.isoformat()}: {d.count:,} contributions' for d in days])
                self.assertIn(f'{sum(d.count for d in days):,}', xml.find('s:desc',ns).text)
                heading = next(n for n in xml.findall('.//s:text',ns) if (n.text or '').startswith(f'{year} —'))
                self.assertEqual((heading.get('font-size'), heading.get('font-weight')), ('19','650'))
                border = next(n for n in xml.findall('.//s:rect',ns) if n.get('width') == '850')
                self.assertEqual(border.get('stroke'), DASHBOARD_THEMES[theme][accent])
                self.assertEqual(xml.get('width'), '900')

    def test_premium_year_section_collapses_only_history(self):
        content = premium_year_section([2025,2026,2027])
        self.assertIn('work-contributions-current-card-dark.svg', content.split('<details>')[0])
        self.assertEqual(content.count('<details>'), 2)
        self.assertEqual(content.count('</details>'), 2)
        self.assertNotIn('<details open', content)
        self.assertLess(content.index('2026 — View contributions'), content.index('2025 — View contributions'))
        for year in (2025,2026):
            self.assertIn(f'work-contributions-{year}-card-dark.svg', content)
        self.assertNotIn('<details>', premium_year_section([2027]))

    def test_fetch_failure_stops_generation(self):
        with patch('generate_work_graph.fetch_calendar', side_effect=[parse_calendar(fixture(), TODAY), ValueError('bad calendar')]):
            with self.assertRaises(ValueError):
                build_outputs('example', 2025, TODAY)

if __name__ == '__main__':
    unittest.main()

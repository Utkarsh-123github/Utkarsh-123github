import sys
from pathlib import Path
from datetime import date, timedelta
import unittest
import xml.etree.ElementTree as ET
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from generate_work_graph import parse_calendar, render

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

if __name__ == '__main__':
    unittest.main()

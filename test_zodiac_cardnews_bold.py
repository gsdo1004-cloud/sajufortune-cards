"""새 카드 디자인과 켜고 끄는 스위치 검증. 네트워크·게시 없음."""
import datetime as dt
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import zodiac_cardnews_bold as b
import zodiac_topview
from scripts import threads_card_assets as a

DAY = '2027-01-01'


def fake_classic(day, *, output_dir, legacy_only):
    for i, n in enumerate(a.expected_names('static_jpeg')):
        noise = Image.effect_noise((1080, 1920), 60 + i)
        noise.paste(255, (0, 0, 540, 1920))
        noise.convert('RGB').save(output_dir / n, quality=60)


class Renderer(unittest.TestCase):
    def test_shows_exact_site_copy(self):
        """카드에 찍힌 글이 사이트 문구와 한 글자도 다르지 않은지, 별 개수가 맞는지."""
        rows, seen, stars = zodiac_topview.build_rows(DAY), [], []
        put, row = b.put, b.star_row

        def spy(dr, xy, text, *args, **kw):
            seen.append(text)
            return put(dr, xy, text, *args, **kw)

        def spy_row(dr, x, base, label, count, *args, **kw):
            stars.append((label, count))
            return row(dr, x, base, label, count, *args, **kw)
        with patch.object(b, 'put', spy), patch.object(b, 'star_row', spy_row):
            self.assertEqual([im.size for im in b.images(DAY)], [(1080, 1350)] * 6)
        joined = ' '.join(seen)
        for sign in b.zpe.ZODIAC12:
            self.assertEqual(seen.count(sign), 2)                       # 본문 + 총정리
        for line in {r['line'] for r in rows.values()}:
            n = sum(r['line'] == line for r in rows.values())
            self.assertEqual(len(re.findall(re.escape(line), joined)), n * 2, line)
        body = [(k, rows[s]['stars'][k]) for s in b.zpe.ZODIAC12 for k in b.STAR_KEYS]
        self.assertEqual(stars, body + [('전체', rows[s]['stars']['전체']) for s in b.zpe.ZODIAC12])
        self.assertIn('2027년 1월 1일 (금)', seen)
        self.assertIn('오늘의 일진 경진일(庚辰日)', seen)

    def test_every_site_line_fits_for_a_year(self):
        lines, start = set(), dt.date(2027, 1, 1)
        for n in range(366):
            lines |= {r['line'] for r in zodiac_topview.build_rows((start + dt.timedelta(n)).isoformat()).values()}
        for line in lines:
            b.fit(line, b.SANS, range(54, 39, -2), b.INNER, 2)
            b.fit(line, b.SANS, range(36, 29, -1), 260, 2)

    def test_longest_dates_and_all_covers_fit(self):
        for n in range(60):                                             # 60일진 + 표지 배색 3종
            b.cover(dt.date(2027, 12, 20) + dt.timedelta(n))

    def test_two_line_text_stays_between_sign_and_stars(self):
        rows = zodiac_topview.build_rows(DAY)
        long = '오늘 기운과 같은 지지라 힘이 몰리니 약속과 일정을 다시 살필 날'
        b.group_card(dt.date(2027, 1, 1), 0, b.GROUPS[0], {**rows, '소띠': {**rows['소띠'], 'line': long}})

    def test_overflow_and_missing_glyph_are_refused(self):
        rows = zodiac_topview.build_rows(DAY)
        for bad in ('가나다라 ' * 30, '가' * 40, '오늘은 좋은 날 \U0001F40E', ''):
            with self.subTest(bad), self.assertRaises(b.LayoutError):
                b.images(DAY, {**rows, '쥐띠': {**rows['쥐띠'], 'line': bad}})
        with self.assertRaises(b.LayoutError):
            b.images(DAY, {**rows, '쥐띠': {**rows['쥐띠'], 'stars': {**rows['쥐띠']['stars'], '금전': 6}}})


class Switch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / 'config').mkdir()

    def switch(self, text):
        (self.root / a.DESIGN).write_text(text, encoding='utf-8')

    def mode(self):
        with patch('zodiac_cardnews_tpl.build', side_effect=fake_classic) as classic:
            a.prepare(DAY, self.root)
        folder = self.root / 'threads_cards' / DAY
        return json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))['mode'], classic.call_count

    def test_repository_default_is_known(self):
        self.assertIn(json.loads((a.ROOT / a.DESIGN).read_text(encoding='utf-8'))['design'], ('classic', 'bold'))

    def test_off_missing_or_broken_switch_keeps_classic(self):
        self.assertEqual(a.design(self.root), 'classic')
        for text in ('{"design":"classic"}', '{"design":"BOLD?"}', '{broken', '[]', 'null', '{"design":["bold"]}'):
            with self.subTest(text):
                self.switch(text)
                self.assertEqual(a.design(self.root), 'classic')
        self.assertEqual(self.mode(), ('static_jpeg', 1))

    def test_on_uses_new_design_and_verifies(self):
        self.switch('{"design":"bold"}')
        self.assertEqual(self.mode(), ('bold_jpeg', 0))
        self.assertEqual(len(a.verify(DAY, self.root)), 6)

    def test_any_failure_falls_back_to_classic(self):
        self.switch('{"design":"bold"}')

        def half(day, out):
            (out / 'card_01.jpg').write_bytes(b'x')
            (out / 'leftover').mkdir()
            raise b.LayoutError('too long')
        with patch.object(b, 'build', side_effect=half):
            self.assertEqual(self.mode(), ('static_jpeg', 1))

    def test_switching_off_before_publish_rebuilds_classic(self):
        self.switch('{"design":"bold"}')
        self.assertEqual(self.mode(), ('bold_jpeg', 0))
        self.switch('{"design":"classic"}')
        self.assertEqual(self.mode(), ('static_jpeg', 1))
        self.assertEqual(self.mode(), ('static_jpeg', 0))               # 다시 돌려도 그대로
        self.assertEqual([p.name for p in (self.root / 'threads_cards').iterdir()], [DAY])

    def test_published_new_cards_are_never_replaced(self):
        self.switch('{"design":"bold"}')
        self.mode()
        (self.root / 'cards' / DAY).mkdir(parents=True)
        (self.root / 'cards' / DAY / 'threads_pub_carousel.json').write_text('{}')
        self.switch('{"design":"classic"}')
        self.assertEqual(self.mode(), ('bold_jpeg', 0))

    def test_missing_font_falls_back_to_classic(self):
        self.switch('{"design":"bold"}')
        b.font.cache_clear()
        b._has_glyph.cache_clear()
        self.addCleanup(b.font.cache_clear)
        with patch.object(b, 'FONT_DIR', self.root):
            self.assertEqual(self.mode(), ('static_jpeg', 1))

    def test_tampered_new_card_is_held(self):
        self.switch('{"design":"bold"}')
        self.mode()
        card = self.root / 'threads_cards' / DAY / 'card_02.jpg'
        card.write_bytes(card.read_bytes() + b'x')
        with self.assertRaisesRegex(ValueError, 'asset hash mismatch'):
            a.verify(DAY, self.root)


if __name__ == '__main__':
    unittest.main()

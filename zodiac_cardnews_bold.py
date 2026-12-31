# -*- coding: utf-8 -*-
"""12띠 카드 새 디자인(색면 + 큰 글자). Threads 캐러셀 전용, 1080x1350 JPEG 6장.

2027 말띠 카드 시안의 배색·배치를 글만 바꿔 끼우는 틀로 옮겼다.
문구는 기존 카드와 똑같이 zodiac_topview.build_rows() 에서만 가져온다.
동물은 지금 카드가 쓰는 배경 그림(assets/bg_sets/set03)에서 한 번 오려 둔 것이다.
외부 호출·브라우저·이미지 생성 없음(PIL 만 사용).

글자가 칸을 넘치거나 글꼴에 없는 글자가 나오면 그림을 억지로 만들지 않고
LayoutError 를 낸다 → scripts/threads_card_assets.py 가 예전 디자인으로 되돌아간다.

미리보기: python zodiac_cardnews_bold.py 2027-01-01 출력폴더
"""
from __future__ import annotations

import datetime as dt
import sys
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import zodiac_prompt_engine as zpe
from ganzhi_zodiac import BRANCHES, KO_TO_BRANCH, STEMS, day_pillar

BASE = Path(__file__).resolve().parent
FONT_DIR = BASE / "assets" / "fonts"
ANIMAL_DIR = BASE / "assets" / "bg_sets" / "animals"
SERIF = "NotoSerifKR-Black-subset.ttf"
SANS = "Pretendard-Bold.otf"

SIZE = W, H = 1080, 1350
MARGIN = 84
INNER = W - MARGIN * 2
NAMES = tuple(f"card_{i:02d}.jpg" for i in range(1, 7))

INK, FIRE, FIRE_DEEP = "#1c2541", "#d4401c", "#b93212"
GOLD, GOLD_DEEP = "#f4b942", "#e5a52b"
MIST, MIST_DEEP, WHITE = "#eef1ec", "#dfe5e0", "#ffffff"
INK_SOFT = "#2b3759"

# 바탕색 → (큰 한자, 띠 이름, 본문, 별점)
ON = {
    FIRE: (FIRE_DEEP, WHITE, WHITE, WHITE),
    GOLD: (GOLD_DEEP, INK, INK, INK),
    INK: (INK_SOFT, WHITE, WHITE, GOLD),
    MIST: (MIST_DEEP, INK, INK, FIRE),
}
ANIMALS = {                                     # 띠 → (파일, 총정리에 쓰는 얼굴 중심 x·y와 지름 비율)
    "쥐띠": ("rat", .53, .205, .84), "소띠": ("ox", .53, .22, .88),
    "호랑이띠": ("tiger", .56, .18, .66), "토끼띠": ("rabbit", .42, .33, .62),
    "용띠": ("dragon", .62, .27, .80), "뱀띠": ("snake", .55, .17, .62),
    "말띠": ("horse", .56, .17, .72), "양띠": ("goat", .54, .17, .92),
    "원숭이띠": ("monkey", .57, .24, .66), "닭띠": ("rooster", .72, .20, .52),
    "개띠": ("dog", .56, .20, .84), "돼지띠": ("pig", .50, .20, .90),
}
COVERS = (FIRE, INK, GOLD)                      # 표지 바탕은 날짜마다 돌아간다
BANDS = ((GOLD, INK, MIST), (FIRE, MIST, INK),  # 본문 4장의 띠 3줄 배색
         (MIST, GOLD, FIRE), (INK, MIST, GOLD))

STEM_HANJA = dict(zip(STEMS, "甲乙丙丁戊己庚辛壬癸"))
BRANCH_HANJA = dict(zip(BRANCHES, "子丑寅卯辰巳午未申酉戌亥"))
GROUPS = [zpe.ZODIAC12[i:i + 3] for i in range(0, 12, 3)]
STAR_KEYS = ("전체", "금전", "연애", "건강")


class LayoutError(ValueError):
    """글자가 칸에 들어가지 않거나 글꼴에 없는 글자가 있다."""


@lru_cache(maxsize=128)
def font(name: str, size: int):
    path = FONT_DIR / name
    if not path.is_file():
        raise LayoutError(f"font missing: {name}")
    return ImageFont.truetype(str(path), size)


@lru_cache(maxsize=4096)
def _has_glyph(name: str, ch: str) -> bool:
    if ch.isspace():
        return True
    f = font(name, 40)
    missing = f.getmask("\U000F1234")
    got = f.getmask(ch)
    return not (got.size == missing.size and bytes(got) == bytes(missing))


def need_glyphs(name: str, text: str) -> None:
    lost = sorted({c for c in text if not _has_glyph(name, c)})
    if lost:
        raise LayoutError(f"{name} has no glyph for {lost}")


def wrap(text: str, f, max_w: int) -> list[str]:
    """어절 단위 줄바꿈. 마지막 줄에 한 어절만 남지 않게 줄 길이를 고르게 맞춘다."""
    words = text.split()
    if not words:
        raise LayoutError("empty text")

    def greedy(limit):
        lines, cur = [], words[0]
        for w in words[1:]:
            if f.getlength(f"{cur} {w}") <= limit:
                cur = f"{cur} {w}"
            else:
                lines.append(cur)
                cur = w
        return lines + [cur]

    best = greedy(max_w)
    if any(f.getlength(line) > max_w for line in best):
        raise LayoutError(f"word wider than column: {text}")
    if len(best) > 1:
        for limit in range(max_w, max_w // 3, -12):   # 줄 수는 그대로, 폭만 좁혀 본다
            trial = greedy(limit)
            if len(trial) > len(best) or any(f.getlength(x) > limit for x in trial):
                break
            best = trial
    return best


def fit(text: str, name: str, sizes: range, max_w: int, max_lines: int):
    """칸에 맞는 가장 큰 글자 크기를 고른다. 최소 크기로도 안 되면 LayoutError."""
    need_glyphs(name, text)
    for size in sizes:
        f = font(name, size)
        try:
            lines = wrap(text, f, max_w)
        except LayoutError:
            continue
        if len(lines) <= max_lines:
            return f, lines
    raise LayoutError(f"text does not fit: {text}")


def put(dr, xy, text, name, size, fill, *, anchor="ls", box=None):
    """한 줄을 찍는다. box(왼쪽, 위, 오른쪽, 아래)를 넘으면 LayoutError."""
    need_glyphs(name, text)
    f = font(name, size)
    l, t, r, b = dr.textbbox(xy, text, font=f, anchor=anchor)
    bl, bt, br, bb = box or (MARGIN - 12, 40, W - MARGIN + 12, H - 40)
    if l < bl or t < bt or r > br or b > bb:
        raise LayoutError(f"text leaves its box: {text}")
    dr.text(xy, text, font=f, fill=fill, anchor=anchor)


def ghost(im, ch: str, size: int, cx: int, cy: int, fill, clip) -> None:
    """바탕에 비치는 큰 한자. clip 바깥은 일부러 잘라 낸다."""
    need_glyphs(SERIF, ch)
    x0, y0, x1, y1 = clip
    layer = Image.new("L", (x1 - x0, y1 - y0), 0)
    ImageDraw.Draw(layer).text((cx - x0, cy - y0), ch, font=font(SERIF, size),
                               fill=255, anchor="mm")
    im.paste(Image.new("RGB", layer.size, fill), (x0, y0), layer)


@lru_cache(maxsize=12)
def animal(sign: str) -> Image.Image:
    """흰 테두리를 두르고 배경을 지운 한복 동물."""
    path = ANIMAL_DIR / f"{ANIMALS[sign][0]}.webp"
    if not path.is_file():
        raise LayoutError(f"animal missing: {path.name}")
    im = Image.open(path).convert("RGBA")
    if im.height < 300 or im.getchannel("A").getextrema() != (0, 255):
        raise LayoutError(f"animal is not a cutout: {path.name}")
    return im


def stand(im, sign: str, cx: float, foot: int, *, height: int, width: int) -> tuple[int, int, int, int]:
    """동물을 (height, width) 안에 비율대로 줄여 발끝을 foot 에 맞춰 세운다."""
    a = animal(sign)
    k = min(height / a.height, width / a.width, 1)
    a = a.resize((round(a.width * k), round(a.height * k)), Image.LANCZOS)
    x, y = round(cx - a.width / 2), foot - a.height
    if x < 0 or y < 0 or x + a.width > W or foot > H:
        raise LayoutError(f"animal leaves the card: {sign}")
    im.paste(a, (x, y), a)
    return x, y, x + a.width, foot


def face(im, sign: str, cx: int, cy: int, d: int, ring) -> None:
    """동그라미 안의 동물 얼굴."""
    a, (_, fx, fy, part) = animal(sign), ANIMALS[sign]
    side = a.width * part
    x, y = a.width * fx - side / 2, a.height * fy - side / 2
    disc = Image.new("RGBA", (d * 3, d * 3), WHITE)
    crop = a.transform((d * 3, d * 3), Image.EXTENT, (x, y, x + side, y + side), Image.BICUBIC)
    disc.alpha_composite(crop)
    mask = Image.new("L", disc.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, d * 3 - 1, d * 3 - 1), fill=255)
    ImageDraw.Draw(disc).ellipse((0, 0, d * 3 - 1, d * 3 - 1), outline=ring, width=9)
    im.paste(disc.convert("RGB").resize((d, d), Image.LANCZOS), (cx - d // 2, cy - d // 2),
             mask.resize((d, d), Image.LANCZOS))


def date_full(day: dt.date) -> str:
    return f"{day.year}년 {day.month}월 {day.day}일 ({'월화수목금토일'[day.weekday()]})"


def draw_star(dr, x: float, y: float, r: float, fill, on: bool) -> None:
    """글꼴 차이를 타지 않도록 별을 직접 그린다. (x, y)는 중심."""
    from math import cos, pi, sin
    pts = [(x + (r if i % 2 == 0 else r * .42) * sin(i * pi / 5),
            y - (r if i % 2 == 0 else r * .42) * cos(i * pi / 5)) for i in range(10)]
    if on:
        dr.polygon(pts, fill=fill)
    else:
        dr.line(pts + pts[:2], fill=fill, width=2, joint="curve")


def star_row(dr, x, base, label, count, size, fill, *, gap=8, right=W - MARGIN + 12) -> float:
    """'전체 ★★★★☆' 한 묶음. 오른쪽 끝 x 를 돌려준다."""
    if not isinstance(count, int) or not 0 <= count <= 5:
        raise LayoutError(f"invalid star count: {label}={count}")
    r = size * .43
    f = font(SANS, size)
    dr.text((x, base), label, font=f, fill=fill, anchor="ls")
    x += f.getlength(label) + size * .4 + r
    for i in range(5):
        draw_star(dr, x, base - size * .36, r, fill, i < count)
        x += r * 2 + gap
    end = x - r - gap
    if end > right:
        raise LayoutError(f"stars leave the card: {label}")
    return end


def cover(day: dt.date) -> Image.Image:
    ground = COVERS[day.toordinal() % len(COVERS)]
    shade, title, body, _ = ON[ground]
    accent = FIRE_DEEP if ground == GOLD else GOLD
    pillar = day_pillar(day)
    im = Image.new("RGB", SIZE, ground)
    ghost(im, BRANCH_HANJA[pillar[1]], 900, 830, 400, shade, (0, 0, W, H))
    dr = ImageDraw.Draw(im)
    put(dr, (MARGIN, 136), date_full(day), SANS, 52, body)
    put(dr, (MARGIN - 6, 344), "오늘의", SERIF, 190, title)
    put(dr, (MARGIN - 6, 548), "운세", SERIF, 190, title)
    put(dr, (MARGIN, 670), "12띠 전체 흐름", SERIF, 70, accent)
    put(dr, (MARGIN, 738), f"오늘의 일진 {pillar}일({STEM_HANJA[pillar[0]]}{BRANCH_HANJA[pillar[1]]}日)",
        SERIF, 38, body)
    # 12띠가 두 줄로 모인 그림. 뒷줄부터 세워 앞줄이 겹치게 한다.
    for signs, foot, tall in ((zpe.ZODIAC12[:6], 1070, 286), (zpe.ZODIAC12[6:], 1312, 286)):
        for i, sign in enumerate(signs):
            stand(im, sign, 110 + i * 172, foot, height=tall, width=196)
    return im


HEAD = 150
BAND = (H - HEAD) // 3
TEXT_W = 670                                    # 글 칸. 오른쪽은 동물 자리


def group_card(day: dt.date, index: int, signs, rows) -> Image.Image:
    im = Image.new("RGB", SIZE, WHITE)
    dr = ImageDraw.Draw(im)
    put(dr, (MARGIN, 96), "오늘의 띠별운세", SERIF, 50, INK)
    put(dr, (W - MARGIN, 94), date_full(day), SANS, 36, INK, anchor="rs")
    for i, sign in enumerate(signs):
        top, ground = HEAD + BAND * i, BANDS[index % len(BANDS)][i]
        shade, title, body, star = ON[ground]
        box = (0, top, W, top + BAND)
        dr.rectangle((0, top, W, top + BAND - 1), fill=ground)
        ghost(im, BRANCH_HANJA[KO_TO_BRANCH[sign[:-1]]], 440, W - 330, top + BAND // 2 - 20, shade, box)
        stand(im, sign, W - 172, top + BAND - 12, height=BAND - 26, width=290)
        r = rows[sign]
        put(dr, (MARGIN - 4, top + 118), sign, SERIF, 92, title, box=box)
        # 되도록 한 줄로 크게. 한 줄로 안 되면 두 줄로 나누고 별점과 떨어뜨린다.
        try:
            f, lines = fit(r["line"], SANS, range(54, 43, -2), TEXT_W, 1)
        except LayoutError:
            f, lines = fit(r["line"], SANS, range(46, 39, -2), TEXT_W, 2)
        step = round(f.size * 1.26)
        y = top + (212 if len(lines) == 1 else 186)
        for line in lines:
            put(dr, (MARGIN, y), line, SANS, f.size, body,       # 띠 이름과 별점 사이
                box=(MARGIN - 12, top + 130, MARGIN + TEXT_W + 6, top + 268))
            y += step
        for n, key in enumerate(STAR_KEYS):
            star_row(dr, MARGIN + (n % 2) * 312, top + 304 + (n // 2) * 54, key,
                     r["stars"][key], 36, star, gap=6, right=MARGIN + TEXT_W + 6)
    return im


def summary(day: dt.date, rows) -> Image.Image:
    im = Image.new("RGB", SIZE, MIST)
    dr = ImageDraw.Draw(im)
    page = (40, 30, W - 40, H - 30)
    put(dr, (MARGIN - 24, 124), "12띠 총정리", SERIF, 76, INK, box=page)
    put(dr, (W - MARGIN + 24, 120), date_full(day), SANS, 38, INK, anchor="rs", box=page)
    x0, y0, gap, cols = 60, 170, 14, 3
    cw = (W - x0 * 2 - gap * (cols - 1)) // cols
    ch = 252
    for i, sign in enumerate(zpe.ZODIAC12):
        r = rows[sign]
        x, y = x0 + (i % cols) * (cw + gap), y0 + (i // cols) * (ch + gap)
        best = r["stars"]["전체"] == 5
        box = (x + 10, y, x + cw - 10, y + ch)
        dr.rectangle((x, y, x + cw - 1, y + ch - 1), fill=GOLD if best else MIST_DEEP)
        put(dr, (x + 22, y + 66), sign, SERIF, 50, INK, box=(x + 10, y, x + cw - 90, y + ch))
        face(im, sign, x + cw - 48, y + 48, 76, FIRE if not best else INK)
        star_row(dr, x + 24, y + 122, "전체", r["stars"]["전체"], 32, FIRE if not best else INK, gap=5)
        f, lines = fit(r["line"], SANS, range(36, 29, -1), cw - 46, 2)
        for j, line in enumerate(lines):
            put(dr, (x + 24, y + 172 + j * 46), line, SANS, f.size, INK, box=box)
    put(dr, (x0, 1264), "1~2월생은 입춘을 기준으로 띠가 달라질 수 있습니다.", SANS, 29, "#4c5768", box=page)
    put(dr, (x0, 1306), "전통 명리 관점의 인문·교양 콘텐츠입니다.", SANS, 29, "#4c5768", box=page)
    return im


def images(date_iso: str, rows: dict | None = None) -> list[Image.Image]:
    day = dt.date.fromisoformat(date_iso)
    if rows is None:
        from zodiac_topview import build_rows   # 사이트·기존 카드와 같은 문구
        rows = build_rows(date_iso)
    if set(rows) != set(zpe.ZODIAC12):
        raise LayoutError("twelve signs required")
    return ([cover(day)]
            + [group_card(day, i, g, rows) for i, g in enumerate(GROUPS)]
            + [summary(day, rows)])


def build(date_iso: str, output_dir: Path) -> list[Path]:
    ready = images(date_iso)                    # 여섯 장이 다 된 뒤에만 파일을 쓴다
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, im in zip(NAMES, ready):
        im.save(output_dir / name, "JPEG", quality=95, subsampling=0, optimize=True)
        paths.append(output_dir / name)
    return paths


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("사용법: python zodiac_cardnews_bold.py YYYY-MM-DD 출력폴더")
    for p in build(sys.argv[1], Path(sys.argv[2])):
        print(p, p.stat().st_size // 1024, "KB")

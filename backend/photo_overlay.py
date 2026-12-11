from math import ceil, cos, pi, sin
from pathlib import Path
from unicodedata import category, normalize

from PIL import Image, ImageDraw, ImageFont
from starlette.exceptions import HTTPException


FONT = Path(__file__).with_name('fonts') / 'Nunito.ttf'
SCALES = {'small': 0.035, 'medium': 0.05, 'large': 0.07}
PALETTES = {
    'rose': ('#ffe1ed', '#512039'),
    'paper': ('#fff4df', '#35291e'),
    'dusk': ('#242039', '#fff5ff'),
}
FLAGS = {
    'norway': ('#ba0c2f', '#ffffff', '#00205b'),
    'denmark': ('#c8102e', '#ffffff', None),
    'sweden': ('#006aa7', '#fecc00', None),
}
ICONS = {'none', 'flower', 'heart', 'sparkles', 'mountain', *FLAGS}
VERTICAL = ('top', 'bottom')
HORIZONTAL = ('left', 'center', 'right')
POSITIONS = {f'{vertical}-{horizontal}' for vertical in VERTICAL for horizontal in HORIZONTAL}


def read_overlay(value: object, kind: str) -> dict | None:
    if value is None:
        return None
    if kind != 'image':
        raise HTTPException(400, 'On-photo captions are available for photos.')
    if not isinstance(value, dict):
        raise HTTPException(400, 'Choose a valid on-photo caption.')

    text = value.get('text', '')
    if not isinstance(text, str) or any(category(char) in ('Cc', 'Cs') and char not in '\t\r\n' for char in text):
        raise HTTPException(400, 'Enter an on-photo caption with up to 96 characters.')
    text = normalize('NFC', ' '.join(text.split()))
    if len(text) > 96:
        raise HTTPException(400, 'Enter an on-photo caption with up to 96 characters.')

    result = {'text': text}
    for key, default, options in (
        ('icon', 'none', ICONS), ('position', 'bottom-left', POSITIONS),
        ('size', 'medium', SCALES), ('appearance', 'rose', PALETTES),
    ):
        choice = value.get(key, default)
        if not isinstance(choice, str) or choice not in options:
            raise HTTPException(400, 'Choose a valid icon, position, size and style.')
        result[key] = choice
    if (point := value.get('point')) is not None:
        if not isinstance(point, dict) or any(type(point.get(axis)) is not int or not 0 <= point[axis] <= 1000 for axis in ('x', 'y')):
            raise HTTPException(400, 'Choose a caption position within the photo.')
        result['point'] = {'x': point['x'], 'y': point['y']}
    return result if text or result['icon'] != 'none' else None


def make_icon(kind: str, size: int) -> Image.Image:
    with Image.new('RGBA', (100, 100)) as icon:
        draw = ImageDraw.Draw(icon)
        if kind in FLAGS:
            field, cross, inset = FLAGS[kind]
            draw.rectangle((4, 18, 95, 81), fill=field)
            draw.rectangle((30, 18, 44, 81), fill=cross)
            draw.rectangle((4, 42, 95, 57), fill=cross)
            if inset:
                draw.rectangle((34, 18, 40, 81), fill=inset)
                draw.rectangle((4, 46, 95, 53), fill=inset)
        elif kind == 'flower':
            for petal in range(5):
                angle = petal * 2 * pi / 5 - pi / 2
                x, y = 50 + 27 * cos(angle), 50 + 27 * sin(angle)
                draw.ellipse((x - 18, y - 18, x + 18, y + 18), fill='#d3477a')
            draw.ellipse((35, 35, 65, 65), fill='#ffc550')
        elif kind == 'heart':
            color = '#df4679'
            draw.ellipse((5, 12, 55, 63), fill=color)
            draw.ellipse((45, 12, 95, 63), fill=color)
            draw.polygon(((12, 48), (88, 48), (50, 92)), fill=color)
        elif kind == 'sparkles':
            for x, y, radius, color in ((39, 55, 31, '#dd9a35'), (76, 28, 17, '#d3477a'), (84, 73, 11, '#dd9a35')):
                inner = radius // 4
                draw.polygon(((x, y - radius), (x + inner, y - inner), (x + radius, y), (x + inner, y + inner),
                              (x, y + radius), (x - inner, y + inner), (x - radius, y), (x - inner, y - inner)), fill=color)
        elif kind == 'mountain':
            draw.polygon(((3, 85), (44, 12), (82, 85)), fill='#75629f')
            draw.polygon(((46, 85), (74, 40), (98, 85)), fill='#57487e')
            draw.polygon(((31, 35), (44, 12), (57, 37), (47, 33), (41, 40)), fill='#fff4df')
        return icon.resize((size, size), Image.Resampling.LANCZOS)


def wrap_text(text: str, font: ImageFont.FreeTypeFont, limit: int) -> str:
    lines = []
    line = ''
    for word in text.split():
        candidate = f'{line} {word}' if line else word
        if font.getlength(candidate) <= limit:
            line = candidate
            continue
        if line:
            lines.append(line)
        line = ''
        for char in word:
            if line and font.getlength(line + char) > limit:
                lines.append(line)
                line = ''
            line += char
    return '\n'.join([*lines, line])


def make_badge(width: int, height: int, size: int, overlay: dict) -> Image.Image | None:
    icon_kind = overlay['icon']
    background, foreground = PALETTES[overlay['appearance']]
    with Image.new('RGBA', (1, 1)) as measure:
        draw = ImageDraw.Draw(measure)
        while size > 0:
            font = ImageFont.truetype(FONT, size)
            font.set_variation_by_axes([760])
            padding = max(1, round(size * 0.52))
            icon_size = ceil(size * 1.17) if icon_kind != 'none' else 0
            gap = round(size * 0.3) if icon_size and overlay['text'] else 0
            spacing = round(size * 0.14)
            limit = width - 2 * padding - icon_size - gap
            if limit < 1 and overlay['text']:
                size -= 1
                continue
            text = wrap_text(overlay['text'], font, limit)
            left, top, right, bottom = draw.multiline_textbbox((0, 0), text, font=font, spacing=spacing)
            content_height = max(bottom - top, icon_size)
            badge_width = right - left + icon_size + gap + 2 * padding
            badge_height = content_height + 2 * padding
            if badge_width <= width and badge_height <= height:
                break
            size -= 1
        else:
            return None

    badge = Image.new('RGBA', (badge_width, badge_height))
    draw = ImageDraw.Draw(badge)
    draw.rounded_rectangle((0, 0, badge_width - 1, badge_height - 1), radius=round(size * 0.6), fill=background)
    if icon_size:
        with make_icon(icon_kind, icon_size) as icon:
            badge.alpha_composite(icon, (padding, (badge_height - icon_size) // 2))
    if text:
        x = padding + icon_size + gap - left
        y = (badge_height - (bottom - top)) // 2 - top
        draw.multiline_text((x, y), text, font=font, fill=foreground, spacing=spacing)
    return badge


def layout(width: int, height: int, overlay: dict) -> tuple[Image.Image, int, int, int] | None:
    short_side = min(width, height)
    margin = round(short_side * 0.05)
    font_size = max(1, round(short_side * SCALES[overlay['size']]))
    badge = make_badge(width - 2 * margin, height - 2 * margin, font_size, overlay)
    if badge is None:
        return None
    vertical, horizontal = overlay['position'].split('-')
    point = overlay.get('point') or {
        'x': {'left': 0, 'center': 500, 'right': 1000}[horizontal],
        'y': {'top': 0, 'bottom': 1000}[vertical],
    }
    x = margin + (width - 2 * margin - badge.width) * point['x'] // 1000
    y = margin + (height - 2 * margin - badge.height) * point['y'] // 1000
    return badge, x, y, margin


def apply(image: Image.Image, overlay: dict) -> None:
    placement = layout(*image.size, overlay)
    if placement is None:
        return
    badge, x, y, _ = placement
    with badge:
        if image.mode == 'RGBA':
            image.alpha_composite(badge, (x, y))
        else:
            image.paste(badge, (x, y), badge)

"""The designed gallery, Navi's contact proof and the printable book share one sequence."""
from collections.abc import Iterator
from io import BytesIO
from math import ceil, sqrt
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont

PALETTES = {
    "paper": ("#faf9f5", "#24261f", "#63675c"),
    "sand": ("#f1e5d5", "#422e23", "#77523e"),
    "ink": ("#15191c", "#f2f1e8", "#b5bdbf"),
}
SIZES = {"hero": 1, "pair": 2, "trio": 3, "panorama": 1, "opener": 1, "feature": 2, "details": 3}
FONT = Path(__file__).with_name("fonts") / "Nunito.ttf"
# Landscape A4 in points.
WIDTH, HEIGHT = 297 * 72 / 25.4, 210 * 72 / 25.4
MARGIN, GAP = 40, 12


def theme(items: list[dict]) -> tuple[str, str] | None:
    for item in items:
        if item.get("layout") in SIZES:
            palette = item.get("palette", "paper")
            return (palette if palette in PALETTES else "paper",
                    "sans" if item.get("typography") == "sans" else "serif")
    return None


def spreads(items: list[dict]) -> Iterator[list[dict]]:
    """Editing a project later can break up a group. Never cross a chapter or lose a photo."""
    index = 0
    while index < len(items):
        start = index
        layout = items[index].get("layout")
        index += 1
        while index < min(len(items), start + SIZES.get(layout, 1)):
            if items[index].get("chapter") or items[index].get("layout") != layout:
                break
            index += 1
        yield items[start:index]


def pages(items: list[dict], cover_id: str | None):
    cover = next((item for item in items if item["id"] == cover_id), None)
    if cover:
        yield True, [cover]
    for group in spreads(items):
        yield False, group


def frames(group: list[dict], is_cover: bool, bottom: float, *, text_height: int = 0):
    """Yield top-left coordinates. Contain the entire edited photograph in each frame."""
    top = (108 if is_cover or group[0].get("chapter") else MARGIN) + text_height
    layout = group[0].get("layout")
    if not is_cover and len(group) == SIZES.get(layout):
        if layout == "panorama":
            yield group[0], 12, top, WIDTH - 24, bottom - top
            return
        if layout == "opener":
            yield group[0], 2 * MARGIN, top + 24, WIDTH - 4 * MARGIN, bottom - top - 48
            return
        if layout in ("feature", "details"):
            available = WIDTH - 2 * MARGIN - GAP
            main = available * .65
            yield group[0], MARGIN, top, main, bottom - top
            # Leave the same caption band under both stacked details.
            height = (HEIGHT - top - GAP) / (len(group) - 1) - (HEIGHT - bottom)
            for index, item in enumerate(group[1:]):
                y = top + index * (height + HEIGHT - bottom + GAP)
                yield item, MARGIN + main + GAP, y, available - main, height
            return
    width = (WIDTH - MARGIN * 2 - GAP * (len(group) - 1)) / len(group)
    for column, item in enumerate(group):
        yield item, MARGIN + column * (width + GAP), top, width, bottom - top


def proof(title: str, items: list[dict], cover_id: str | None, images: dict[str, Path],
          *, cover_item: dict | None = None) -> Image.Image:
    """Show every spread together, with the review turn's stable photo numbers."""
    sequence = list(pages(items, None if cover_item else cover_id))
    if cover_item:
        sequence.insert(0, (True, [cover_item]))
    if not sequence:
        raise ValueError("Select at least one photo.")
    paper, ink, muted = PALETTES[(theme(items) or ("paper", "serif"))[0]]
    columns = max(1, round(sqrt(len(sequence) * HEIGHT / WIDTH)))
    rows = ceil(len(sequence) / columns)
    width = min(840, 1920 // columns, int((1920 // rows - 8) * WIDTH / HEIGHT)) - 8
    scale = width / WIDTH
    height = int(HEIGHT * scale)
    sheet = Image.new("RGB", (columns * (width + 8), rows * (height + 8)), "#878787")
    draw = ImageDraw.Draw(sheet)
    heading = ImageFont.truetype(str(FONT), max(11, round(29 * scale)))
    label = ImageFont.truetype(str(FONT), max(14, round(18 * scale)))
    small = ImageFont.truetype(str(FONT), max(8, round(12 * scale)))

    def shorten(text, font, space):
        if font.getlength(text) <= space:
            return text
        while text and font.getlength(text + "…") > space:
            text = text[:-1]
        return text + "…"

    for i, (cover, group) in enumerate(sequence):
        left = 4 + i % columns * (width + 8)
        top = 4 + i // columns * (height + 8)
        draw.rectangle((left, top, left + width, top + height), fill=paper)
        heading_text = title if cover else group[0].get("chapter", "")
        draw.text((left + width / 2, top + 56 * scale), shorten(heading_text, heading, width - 12),
                  anchor="mm", fill=ink, font=heading)
        for item, x, y, w, h in frames(group, cover, HEIGHT - (66 if cover else 90)):
            with Image.open(images[item["id"]]) as photo:
                photo.thumbnail((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
                center = left + (x + w / 2) * scale
                sheet.paste(photo, (round(center - photo.width / 2), round(top + (y + h / 2) * scale - photo.height / 2)))
            baseline = top + (y + h / 2) * scale + photo.height / 2 + label.size * .68
            text = ("Cover · " if cover else "") + str(item["id"])
            draw.text((center, baseline), text, font=label, anchor="mm", fill=ink, stroke_width=1)
            if not cover and scale > .4:
                name = item.get("title") or item.get("caption", "")
                draw.text((center, baseline + label.size), shorten(name, small, w * scale),
                          anchor="mm", font=small, fill=muted)
    return sheet


def write_pdf(archive: ZipFile, target: Path, title: str, items: list[dict], cover_id: str | None,
              media: dict[str, str], *, introduction: str = "") -> None:
    """Reuse exactly the exported pixels, limiting embedded images to print resolution."""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas

    if "Nunito" not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont("Nunito", str(FONT)))
    palette, typography = theme(items) or ("paper", "serif")
    paper, ink, muted = PALETTES[palette]
    book = Canvas(str(target), pagesize=(WIDTH, HEIGHT), pageCompression=1)
    book.setTitle(title)
    book.setCreator("Fotofix")

    def line(value, x, y, max_width, size, *, heading=False, centered=False):
        # Use the embedded Unicode face for text outside the PDF base font's encoding.
        serif = heading and typography == "serif" and all(ord(ch) < 256 for ch in value)
        font = "Times-Roman" if serif else "Nunito"
        width = pdfmetrics.stringWidth(value, font, size)
        book.setFont(font, size * min(1, max_width / max(width, 1)))
        book.setFillColor(ink if heading else muted)
        draw = book.drawCentredString if centered else book.drawString
        draw(x, HEIGHT - y, value)

    def wrap(text, width):
        # Break long words too. Preserve intentional paragraph breaks.
        lines = []
        for paragraph in text.splitlines():
            start = 0
            while start < len(paragraph):
                stop = min(len(paragraph), start + 256)
                while stop > start + 1 and pdfmetrics.stringWidth(paragraph[start:stop], "Nunito", 10) > width:
                    stop -= 1
                if stop < len(paragraph):
                    space = paragraph.rfind(" ", start, stop + 1)
                    if space > start:
                        stop = space
                lines.append(paragraph[start:stop])
                start = stop
                while start < len(paragraph) and paragraph[start] == " ":
                    start += 1
        return lines

    def begin_page(cover=False):
        book.setFillColor(paper)
        book.rect(0, 0, WIDTH, HEIGHT, fill=1, stroke=0)
        if cover:
            return
        line(title, MARGIN, HEIGHT - 22, WIDTH - 150, 8)
        line(str(book.getPageNumber()).zfill(2), WIDTH - MARGIN, HEIGHT - 22, 24, 9, centered=True)

    def picture(item, x, y, w, h):
        with Image.open(BytesIO(archive.read(media[item["id"]]))) as photo:
            photo.thumbnail((round(w * 300 / 72), round(h * 300 / 72)), Image.Resampling.LANCZOS)
            if photo.has_transparency_data:
                matte = Image.new("RGB", photo.size, paper)
                matte.paste(photo, mask=photo.convert("RGBA").getchannel("A"))
                photo = matte
            data = BytesIO()
            photo.save(data, "JPEG", quality=94, subsampling=0)
            data.seek(0)
            book.drawImage(ImageReader(data), x, HEIGHT - y - h, w, h, preserveAspectRatio=True, anchor="c")
            # Keep the caption beside its own photo even with mixed aspect ratios.
            return y + (h + min(h, w * photo.height / photo.width)) / 2

    def text_pages(heading, value):
        lines = wrap(value, WIDTH - 2 * MARGIN)
        for start in range(0, len(lines), 28):
            begin_page()
            line(heading, MARGIN, 71, WIDTH - 2 * MARGIN, 22, heading=True)
            for n, text in enumerate(lines[start:start + 28]):
                line(text, MARGIN, 110 + 15 * n, WIDTH - 2 * MARGIN, 10)
            book.showPage()

    for cover, group in pages(items, cover_id):
        if not cover and introduction:
            text_pages(title, introduction)
            introduction = ""
        heading = title if cover else group[0].get("chapter", "")
        description = group[0].get("description", "") if heading and not cover else ""
        description_lines = wrap(description, WIDTH - 2 * MARGIN)
        if len(description_lines) > 4:
            text_pages(heading, description)
            description_lines = []
        begin_page(cover)
        for n, text in enumerate(description_lines):
            line(text, WIDTH / 2, 96 + 15 * n, WIDTH - 2 * MARGIN, 10, centered=True)
        if heading:
            line(heading, WIDTH / 2, 71, WIDTH - MARGIN * 2, 35 if cover else 26, centered=True, heading=True)
        notes = [wrap(item.get("caption", ""), w) if not cover else []
                 for item, _, _, w, _ in frames(group, cover, HEIGHT)]
        extra = max(map(len, notes))
        # Long descriptions continue on their own pages instead of shrinking the photographs.
        has_titles = not cover and any(item.get("title") for item in group)
        bottom = HEIGHT - 46 - (28 if has_titles else 0) - (10 + 14 * extra if 0 < extra <= 7 else 0)
        for (item, x, y, w, h), lines in zip(frames(group, cover, bottom, text_height=15 * len(description_lines)), notes):
            baseline = picture(item, x, y, w, h)
            if has_titles:
                line(item.get("title", ""), x + w / 2, baseline + 21, w, 15, heading=True, centered=True)
            if extra <= 7:
                for n, text in enumerate(lines):
                    line(text, x + w / 2, baseline + (40 if has_titles else 19) + 14 * n, w, 10, centered=True)
        book.showPage()
        if extra > 7:
            for item in group:
                text_pages(item.get("title") or title, item.get("caption", ""))
    book.save()

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image

from backend import album_book, album_export, project_edits, project_media


class BookTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.project = root / project_edits.create_project(root, "Sun & sea")["id"]
        sources = []
        for i, color in enumerate(("red", "blue", "yellow", "green", "purple", "orange")):
            photo = root / f"{i}.jpg"
            Image.new("RGB", (100, 200) if i % 2 else (200, 100), color).save(photo)
            sources.append((dict(id=str(i), kind="image", extension=".jpg", size=photo.stat().st_size,
                                 name=photo.name), photo))
        self.images = {item["id"]: path for item, path in sources}
        self.items = project_media.add_items(self.project, sources)["items"]
        for i, item in enumerate(self.items):
            item.update(layout=("hero", "pair", "pair", "trio", "trio", "trio")[i], typography="sans",
                        palette="sand", chapter="<Bay>" if i == 1 else "", title=f"Vår {i}")
        self.cover = self.items[2]["id"]

    def test_sequence_respects_chapters_reordering_and_partial_groups(self):
        def lengths(items):
            return [len(group) for group in album_book.spreads(items)]
        self.assertEqual(lengths(self.items), [1, 2, 3])
        self.items[-1]["chapter"] = "A break"
        self.assertEqual(lengths(self.items), [1, 2, 2, 1])
        self.assertEqual(lengths(self.items[2:]), [1, 2, 1])
        self.assertIsNone(album_book.theme([{}]))
        self.assertEqual(album_book.theme([dict(layout="hero", palette='"><', typography='bad')]), ("paper", "serif"))

    def test_review_proof_includes_every_image_and_a_separate_cover(self):
        items = [dict(item, id=str(i)) for i, item in enumerate(self.items)]
        with album_book.proof("Coast", items, "2", self.images) as proof:
            self.assertEqual(proof.mode, "RGB")
            colors = proof.getcolors(maxcolors=200000)
            for path in self.images.values():
                with Image.open(path) as source:
                    self.assertGreater(dict((color, count) for count, color in colors)[source.getpixel((0, 0))], 100)
        many = [dict(items[0], id=str(i), chapter="W" * 64) for i in range(60)]
        with album_book.proof("Long book", many, "0", {str(i): self.images["0"] for i in range(60)}) as proof:
            self.assertLessEqual(max(proof.size), 2000)

    def test_designed_album_contains_escaped_gallery_and_print_book_at_both_qualities(self):
        snapshots = [(item, self.images[item["sourceId"]]) for item in self.items]
        for quality in ("full", "preview"):
            with self.subTest(quality=quality):
                job = album_export.ExportJob("test", self.project, quality)
                album_export.write_archive(self.project, "Sun & sea", snapshots, self.cover, job)
                with ZipFile(self.project / "album.zip") as archive:
                    self.assertIsNone(archive.testzip())
                    html = archive.read("index.html").decode()
                    self.assertIn('class="book sand sans"', html)
                    self.assertIn('Sun &amp; sea', html)
                    self.assertIn('&lt;Bay&gt;', html)
                    self.assertIn('href="media/003.jpg" data-cover-photo', html)
                    self.assertEqual(html.count(" data-album-photo "), 6)
                    for width in (1, 2, 3):
                        self.assertIn(f'class="spread spread-{width}"', html)
                    pdf = archive.read("book.pdf")
                    self.assertTrue(pdf.startswith(b"%PDF-"))
                    self.assertIn(b"/Count 4", pdf)
                    self.assertEqual(job.completed, 6)

    def test_caption_overflow_has_a_separate_page(self):
        # A later manual edit can be much longer than the automatic shoot brief.
        item = dict(self.items[0], caption="W" * 1000, title="", name="private-name.jpg")
        album_export.write_archive(self.project, "Sea", [(item, self.images["0"])], None,
                                   album_export.ExportJob("test", self.project, "full"))
        with ZipFile(self.project / "album.zip") as archive:
            pdf = archive.read("book.pdf")
            self.assertIn(b"/Count 2", pdf)

    def test_regular_project_uses_existing_gallery(self):
        album_export.write_archive(self.project, "Sea", [(dict(self.items[0], layout=None), self.images["0"])],
                                   None, album_export.ExportJob("test", self.project, "full"))
        with ZipFile(self.project / "album.zip") as archive:
            self.assertNotIn("book.pdf", archive.namelist())
            self.assertIn(b'class="gallery"', archive.read("index.html"))

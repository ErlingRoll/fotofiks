import asyncio
import json
import shutil
import subprocess
import time
import unittest
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import imageio_ffmpeg
from PIL import Image
from starlette.exceptions import HTTPException

from backend import album_export, project_edits, project_media, video_render


async def read_file_prefix(response):
    events = []

    async def send(message):
        events.append(message)

    async def receive():
        await asyncio.Future()

    scope = {"type": "http", "method": "GET", "headers": [(b"range", b"bytes=0-3")], "extensions": {}}
    await response(scope, receive, send)
    return events[0]["status"], b"".join(event.get("body", b"") for event in events)


class AlbumExportTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.title = 'May <Flowers> "2026"'
        project = project_edits.create_project(self.root, self.title)
        self.project = self.root / project["id"]

    def test_inline_edits_preserve_book_and_export_the_saved_snapshot(self):
        source = self.root / "garden.jpg"
        Image.new("RGB", (140, 110), "green").save(source)
        photo, = project_media.add_items(self.project, [(
            dict(id="leaf", kind="image", name=source.name, extension=".jpg", size=source.stat().st_size), source
        )])["items"]
        key = photo["id"]
        project_media.set_cover(self.project, key)
        with project_media.transaction(self.project) as db:
            original = project_media.load_item(db, key)
            original.update(chapter="Forest", layout="opener", language="nb", palette="ink")
            db.execute("UPDATE items SET record = ?", (json.dumps(original),))
        save = project_media.save_album_text
        save(self.project, dict(field="albumTitle", previous=self.title, value="Vår & sommer"))
        save(self.project, dict(field="introduction", previous="", value="Fra nord til sør"))
        changes = dict(title="Furu", caption="Kongle", chapter="Skogen", description="Ved <vannet>")
        for field, value in changes.items():
            save(self.project, dict(itemId=key, field=field, previous=original.get(field, ""), value=value))
        self.assertEqual(album_export.project_name(self.project), self.title)
        self.assertEqual(project_media.album_contents(self.project),
                         ([project_media.display_item(original | changes)], key))
        self.assertIn(b"album:save", album_export.album_preview(self.project, editor=True).body)
        html = album_export.album_preview(self.project).body.decode()
        self.assertIn("<p>1 bilde</p>", html)
        self.assertEqual(album_export.book_layout(self.project)["count"], "1 bilde")
        save(self.project, dict(field="countDisplay", previous="shown", value="hidden"))
        layout = album_export.book_layout(self.project)
        self.assertEqual((layout["title"], layout["introduction"], layout["count"], layout["cover"]),
                         ("Vår & sommer", "Fra nord til sør", "", key))
        self.assertEqual(layout["items"][0]["description"], "Ved <vannet>")
        job_id = self.start_job("preview")
        save(self.project, dict(field="albumTitle", previous="Vår & sommer", value="Høst"))
        save(self.project, dict(itemId=key, field="caption", previous="Kongle", value=""))
        self.wait_for_job(job_id)
        with ZipFile(album_export.download_export(self.project, job_id).path) as archive:
            for page in (html, archive.read("index.html").decode()):
                for label in ("Vår &amp; sommer", "Fra nord til sør", "Skogen", "Ved &lt;vannet&gt;", "Furu", "Kongle"):
                    self.assertIn(label, page)
                self.assertNotIn("album:save", page)
            self.assertNotIn(b"1 bilde", archive.read("index.html"))
            pdf = archive.read("book.pdf")
            self.assertIn(b"/Count 3", pdf)
            if shutil.which("pdftotext"):
                printed = subprocess.check_output(["pdftotext", "-", "-"], input=pdf).decode()
                for label in ("Vår & sommer", "Fra nord til sør", *changes.values()):
                    self.assertIn(label, printed)
        refreshed = album_export.album_preview(self.project).body.decode()
        self.assertIn("Høst", refreshed)
        self.assertNotIn("Kongle", refreshed)

    def test_count_visibility_is_local_reversible_and_frozen_for_export(self):
        source = self.root / "garden.jpg"
        Image.new("RGB", (120, 100), "green").save(source)
        project_media.add_items(self.project, [(
            dict(id="leaf", kind="image", name=source.name, extension=".jpg", size=source.stat().st_size), source
        )])
        before = project_media.album_contents(self.project)
        summary = b"<p>1 item</p>"
        self.assertIn(summary, album_export.album_preview(self.project).body)
        edit = dict(field="countDisplay", previous="shown", value="hidden")
        save = project_media.save_album_text
        with self.assertRaises(HTTPException):
            save(self.project, edit | {"value": "no"})
        save(self.project, edit)
        self.assertNotIn(summary, album_export.album_preview(self.project).body)
        self.assertIn(b"<p hidden>1 item</p>", album_export.album_preview(self.project, editor=True).body)
        job = self.start_job("preview")
        save(self.project, dict(field="countDisplay", previous="hidden", value="shown"))
        self.assertIn(summary, album_export.album_preview(self.project).body)
        self.assertEqual(project_media.album_contents(self.project), before)
        self.wait_for_job(job)
        with ZipFile(album_export.download_export(self.project, job).path) as archive:
            self.assertNotIn(b"1 item", archive.read("index.html"))

    def test_text_conflicts_validation_and_retry(self):
        save = project_media.save_album_text
        edit = dict(field="albumTitle", previous=self.title, value="Sjø")
        self.assertEqual(save(self.project, edit), save(self.project, edit))
        with self.assertRaises(HTTPException) as error:
            save(self.project, edit | {"value": "Sol"})
        self.assertEqual(error.exception.status_code, 409)
        for bad in ({"field": "layout"}, {"value": " "}, {"value": "a" * 121}, {"value": "a\nb"},
                    {"value": None}, {"itemId": "other"}, {"previous": False}, {"field": "title"}):
            with self.subTest(bad=bad):
                with self.assertRaises(HTTPException) as error:
                    save(self.project, {**edit, "previous": "Sjø", **bad})
                self.assertEqual(error.exception.status_code, 400)
        self.assertIn("Sjø", album_export.album_preview(self.project).body.decode())

    def test_empty_album(self):
        preview = album_export.album_preview(self.project)
        self.assertIn(b"Add photos or videos", preview.body)
        self.assertIn("frame-ancestors 'self'", preview.headers["Content-Security-Policy"])
        with self.assertRaises(HTTPException) as error:
            album_export.start_export(self.project)
        self.assertEqual(error.exception.status_code, 400)
        with self.assertRaises(HTTPException) as error:
            album_export.start_export(self.project, quality="unknown")
        self.assertEqual(error.exception.status_code, 400)

    def test_edited_mixed_album_exports_offline_with_audio_and_preserves_snapshot(self):
        photo = self.root / "flower.png"
        Image.new("RGBA", (64, 32), (180, 64, 40, 120)).save(photo)
        clip = self.camera_clip((96, 64))
        first, second = self.add_items(photo, clip)
        settings = project_edits.DEFAULT_ADJUSTMENTS | {"brightness": 12, "warmth": 22, "rotation": 90}
        project_media.update_item(self.project, first["id"], {
            "title": "My little <garden>", "caption": "First line\nSecond line",
            "style": "playful", "adjustments": settings,
            "overlay": {"text": '<Bloom> "day"', "icon": "flower", "position": "bottom-right", "size": "large"},
        })
        project_media.update_item(self.project, second["id"], {
            "title": "A moment in blue", "style": "artsy",
            "adjustments": project_edits.DEFAULT_ADJUSTMENTS | {"saturation": -100},
        })
        project_media.reorder_items(self.project, [second["id"], first["id"]])
        project_media.set_cover(self.project, first['id'])

        response = album_export.album_preview(self.project)
        html = response.body.decode()
        self.assertIn("/album/assets/", html)
        self.assertIn("My little &lt;garden&gt;", html)
        self.assertIn("&lt;Bloom&gt; &quot;day&quot;", html)
        self.assertLess(html.index("A moment in blue"), html.index("My little &lt;garden&gt;"))
        live_cover = f'/api/projects/{self.project.name}/album/assets/{first["id"]}'
        self.assertIn(f'href="{live_cover}" data-cover-photo', html)
        self.assertIn(f'href="{live_cover}" data-album-photo', html)
        self.assertEqual(html.count(' data-album-photo '), 1)
        self.assertIn('class="photo-viewer-close"', html)
        self.assertIn('aria-label="Next photo"', html)
        viewer = html.split('<script>', 1)[1].split('</script>', 1)[0]
        expected_hash = b64encode(sha256(viewer.encode('utf-8')).digest()).decode('ascii')
        self.assertIn(f"script-src 'sha256-{expected_hash}'", response.headers['Content-Security-Policy'])
        preview = album_export.album_asset(self.project, first["id"])
        self.assertEqual(preview.media_type, "image/png")
        self.assertEqual(asyncio.run(read_file_prefix(preview)), (206, b"\x89PNG"))

        job_id = self.start_job("full")
        project_media.remove_item(self.project, first["id"])

        status = self.wait_for_job(job_id)
        self.assertEqual(status["quality"], "full")
        self.assertEqual(status["completed"], 2)
        self.assertEqual(status["total"], 2)

        response = album_export.download_export(self.project, job_id)
        self.assertEqual(response.media_type, "application/zip")
        self.assertIn("-album.zip", response.headers["Content-Disposition"])
        self.assertEqual(asyncio.run(read_file_prefix(response)), (206, b"PK\x03\x04"))
        with ZipFile(response.path) as archive:
            self.assertEqual(archive.testzip(), None)
            offline = archive.read("index.html").decode()
            self.assertIn("May &lt;Flowers&gt; &quot;2026&quot;", offline)
            self.assertIn("First line\nSecond line", offline)
            self.assertIn('class="playful"', offline)
            self.assertIn('class="artsy"', offline)
            self.assertIn('src="media/001.mp4"', offline)
            self.assertIn('src="media/002.png"', offline)
            self.assertIn('href="media/002.png" data-cover-photo', offline)
            self.assertIn('href="media/002.png" data-album-photo', offline)
            self.assertIn(f'<script>{viewer}</script>', offline)
            self.assertNotIn("/api/", offline)
            with Image.open(BytesIO(archive.read("media/001-poster.jpg"))) as poster:
                self.assertEqual(poster.size, (96, 64))
            with Image.open(BytesIO(archive.read("media/002.png"))) as image:
                self.assertEqual(image.size, (32, 64))
                self.assertEqual(image.mode, "RGBA")
                self.assertEqual(image.getpixel((0, 0))[-1], 120)
                self.assertNotEqual(image.getpixel((0, 0))[:3], (180, 64, 40))
                self.assertEqual(image.getchannel("A").getextrema(), (120, 255))
            exported_video = self.root / "exported.mp4"
            exported_video.write_bytes(archive.read("media/001.mp4"))
        audio = video_render.run(exported_video, ["-map", "0:a:0", "-f", "wav", "pipe:1"], timeout=20)
        self.assertTrue(audio.startswith(b"RIFF"))
        self.assertGreater(len(audio), 500)

    def test_export_identity_survives_edits_and_quality_changes(self):
        photo = self.root / "flower.jpg"
        Image.new("RGB", (1600, 1000), (90, 150, 210)).save(photo)
        item, clip = self.add_items(photo, self.camera_clip((96, 64)))
        files = []
        for quality in ("preview", "full"):
            if quality == "full":
                project_media.update_item(self.project, item["id"], {
                    "adjustments": project_edits.DEFAULT_ADJUSTMENTS | {"brightness": 15},
                })
            job_id = self.start_job(quality)
            self.wait_for_job(job_id)
            response = album_export.download_export(self.project, job_id)
            with ZipFile(response.path) as archive:
                html = archive.read("index.html").decode()
                self.assertEqual(html.count(f'data-fotofiks-id="{item["id"]}"'), 1)
                self.assertEqual(html.count(f'data-fotofiks-id="{clip["id"]}"'), 1)
                files.append(archive.read("media/001.jpg"))
        self.assertNotEqual(*files)

    def test_preview_zip_uses_smaller_renditions(self):
        photo = self.root / "wide.jpg"
        Image.new("RGB", (1800, 1200), (90, 150, 210)).save(photo)
        clip = self.camera_clip((1440, 960))
        item, _ = self.add_items(photo, clip)
        project_media.update_item(self.project, item["id"], {
            "overlay": {"icon": "norway", "position": "top-left", "size": "large"},
        })
        project_media.set_cover(self.project, item['id'])

        job_id = self.start_job("preview")
        status = self.wait_for_job(job_id)
        self.assertEqual(status["quality"], "preview")
        response = album_export.download_export(self.project, job_id)
        self.assertIn("-album-preview.zip", response.headers["Content-Disposition"])
        self.assertEqual(asyncio.run(read_file_prefix(response)), (206, b"PK\x03\x04"))
        with ZipFile(response.path) as archive:
            offline = archive.read("index.html").decode()
            self.assertIn('href="media/001.jpg" data-cover-photo', offline)
            self.assertIn('href="media/001.jpg" data-album-photo', offline)
            with Image.open(BytesIO(archive.read("media/001.jpg"))) as image:
                self.assertEqual(image.size, (1200, 800))
                bg_red, bg_green, bg_blue = image.getpixel((70, 45))
                self.assertGreater(min(bg_red, bg_green, bg_blue), 200)
            preview_clip = self.root / "preview.mp4"
            preview_clip.write_bytes(archive.read("media/002.mp4"))
        frame = video_render.run(
            preview_clip, ["-map", "0:v:0", "-frames:v", "1", "-c:v", "png", "-f", "image2pipe", "pipe:1"],
            timeout=20,
        )
        with Image.open(BytesIO(frame)) as image:
            self.assertEqual(image.width, 1280)
            self.assertLess(image.height, 960)

    def camera_clip(self, size):
        path = self.root / "camera.mov"
        width, height = size
        subprocess.run([
            imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=blue:s={width}x{height}:r=8:d=0.5",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=0.5",
            "-c:v", "mpeg4", "-c:a", "pcm_s16le", str(path),
        ], check=True, timeout=20)
        return path

    def add_items(self, photo, clip):
        sources = [
            ({"id": str(index), "kind": kind, "name": path.name, "extension": path.suffix,
              "size": path.stat().st_size}, path)
            for index, (path, kind) in enumerate(((photo, "image"), (clip, "video")))
        ]
        return project_media.add_items(self.project, sources)["items"]

    def start_job(self, quality):
        start = album_export.start_export(self.project, quality=quality)
        self.assertEqual(start.status_code, 202)
        job_id = json.loads(start.body)["id"]
        self.addCleanup(self.clear_job, job_id)
        return job_id

    def wait_for_job(self, job_id):
        stop = time.monotonic() + 20
        while time.monotonic() < stop:
            status = json.loads(album_export.export_status(self.project, job_id).body)
            if status["state"] in ("ready", "failed"):
                self.assertEqual(status["state"], "ready", status.get("error"))
                return status
            time.sleep(0.02)
        self.fail("Export timed out.")

    @staticmethod
    def clear_job(job_id):
        with album_export.JOBS_LOCK:
            album_export.remove_job(album_export.JOBS[job_id])


class TripExportTests(unittest.TestCase):
    def test_dated_export_with_manual_dates_and_clock_changes(self):
        from backend import turprep
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        project = root / project_edits.create_project(root, 'Test trip')['id']
        sources = []
        for i in range(117):
            path = root / f'{i}.jpg'
            tags = Image.Exif()
            if i != 0:
                tags[36867] = f'2026:12:{18+i%9} 19:15:00'
                if i % 2:
                    tags[36881] = '+01:00'
            Image.new('RGB', (40, 30), 'teal').save(path, exif=tags)
            sources.append((dict(id=str(i), kind='image', name=path.name,
                                 extension='.jpg', size=path.stat().st_size), path))
        project_media.add_items(project, sources)
        with project_media.transaction(project) as db:
            item = project_media.load_items(db)[0]
            item.update(chapter='Gardermoen', layout='opener', title='Test', caption='Flight')
            db.execute('UPDATE items SET record = ? WHERE id = ?', (json.dumps(item), item['id']))
        from backend.album_export import book_layout
        book = book_layout(project)
        self.assertEqual(book["theme"], "book paper serif")
        self.assertEqual(book["items"][0]["layout"], "opener")
        self.assertEqual(book["items"][0]["chapter"], "Gardermoen")
        self.assertEqual(sum(page["span"] for page in book["items"]), 117)
        self.assertNotIn(".jpg", json.dumps(book))
        self.assertNotIn("Flight", json.dumps(book))
        texts = turprep.caption_rows(project)
        self.assertEqual([page["id"] for page in book["items"]], [row["fotofiksId"] for row in texts])
        self.assertEqual(len(texts), 117)
        self.assertEqual(texts[0], dict(fotofiksId=item['id'], title='Gardermoen · Test', caption='Flight'))
        self.assertEqual(texts[1]['title'], '')
        self.assertEqual(turprep.album_text(dict(chapter='Øy', description='Æ', title='', caption='Å')),
                         dict(title='Øy', caption='Æ\nÅ'))
        data = turprep.review(project, dict(trip='Asia/Tokyo'))
        self.assertFalse(data['rows'][0]['local'])
        self.assertTrue(data['rows'][1]['local'].startswith('2026-12-20 03:15:00'))
        self.assertFalse(data['rows'][2]['local'])
        with self.assertRaises(HTTPException):
            turprep.review(project, dict(trip='not-a-zone'))
        data = turprep.review(project, dict(trip='Asia/Tokyo', camera='Europe/Oslo'))
        dates = {r['id']: r['local'][:10] or '2026-12-18' for r in data['rows']}
        plan = dict(first='2026-12-18', last='2026-12-27', revision=data['revision'], dates=dates)
        for bad in [dict(revision='wrong'), dict(dates={}), dict(first='2026-12-19')]:
            with self.assertRaises(HTTPException):
                album_export.start_export(project, trip_plan=plan | bad)
        for quality in ['full', 'preview']:
            job = json.loads(album_export.start_export(project, quality=quality, trip_plan=plan).body)['id']
            self.addCleanup(AlbumExportTests.clear_job, job)
            stop = time.monotonic() + 30
            while time.monotonic() < stop:
                status = json.loads(album_export.export_status(project, job).body)
                if status['state'] in ('ready', 'failed'):
                    break
                time.sleep(.02)
            self.assertEqual(status['state'], 'ready', status)
            self.assertEqual(status['completed'], 117)
            self.assertEqual(len(status['days']), 10)
            with self.assertRaises(HTTPException):
                album_export.download_export(project, job, '../album')
            seen = []
            for day in status['days']:
                response = album_export.download_export(project, job, day['date'])
                with ZipFile(response.path) as archive:
                    self.assertNotIn('book.pdf', archive.namelist())
                    meta = json.loads(archive.comment)
                    self.assertEqual(meta['date'], day['date'])
                    self.assertEqual(meta['ids'], [key for key, value in dates.items() if value == day['date']])
                    page = archive.read('index.html').decode()
                    self.assertEqual(page.count('data-fotofiks-id='), day['count'])
                    if day['date'] == '2026-12-18':
                        self.assertIn('Gardermoen · Test', page)
                        self.assertIn('Flight', page)
                    seen.extend(meta['ids'])
                album_export.release_download(response.job)
            self.assertCountEqual(seen, list(dates))

    def test_large_day_stays_one_full_quality_zip(self):
        from types import SimpleNamespace
        from backend import turprep
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder / "test.jpg"
            Image.new("RGB", (32, 32), "blue").save(source)
            photos = [(dict(id=f"{n:032x}", name="test.jpg", kind="image", title="", caption=""), source)
                      for n in range(3)]
            job = SimpleNamespace(quality="full", id="f"*32, dates={item["id"]: "2026-12-21" for item, _ in photos})

            def render(archive, folder, row, path, index, *, preview):
                self.assertFalse(preview)
                url = f"media/{index:03}.jpg"
                # A sparse fixture exercises the real archive size without large memory allocations.
                archive.fp.seek(45 * 1024**2, 1)
                archive.start_dir = archive.fp.tell()
                archive.write(path, url)
                return f'<figure data-fotofiks-id="{row["id"]}"></figure>', url

            days = turprep.write_days(folder, "Test", photos, None, job, render, lambda: None)
            self.assertEqual(len(days), 1)
            self.assertGreater(days[0]["size"], 128 * 1024**2)
            with ZipFile(folder / "2026-12-21.zip") as archive:
                self.assertEqual(json.loads(archive.comment)["ids"], list(job.dates))
                self.assertEqual(archive.read("media/003.jpg"), source.read_bytes())

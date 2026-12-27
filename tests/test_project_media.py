import asyncio
import unittest
from base64 import b64decode
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from PIL import Image, ImageChops
from starlette.exceptions import HTTPException

from backend import project_edits, project_media


def read_response(response, headers=None):
    events = []

    async def receive():
        await asyncio.Future()

    async def send(event):
        events.append(event)

    scope = {"type": "http", "method": "GET", "headers": headers or [], "asgi": {"spec_version": "2.4"}}
    asyncio.run(response(scope, receive, send))
    return events[0]["status"], b"".join(event["body"] for event in events if event["type"] == "http.response.body")


class ProjectMediaTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        project = project_edits.create_project(self.root / "projects", "Sunday walk")
        self.project = self.root / "projects" / project["id"]

    def source(self, name, kind="image"):
        path = self.root / name
        if kind == "image":
            Image.new("RGB", (60, 40), "tomato").save(path)
        else:
            path.write_bytes(b"original video bytes")
        return {"id": name, "name": name, "extension": path.suffix, "kind": kind, "size": path.stat().st_size}, path

    def test_nested_folders_preserve_album_and_edits(self):
        project = self.project
        self.assertEqual(project_media.list_folders(project), [])
        root = project_media.create_folder(project, {"name": "Trip"})
        child = project_media.create_folder(project, {"parentId": root["id"], "name": "Day one"})
        self.assertCountEqual(project_media.list_folders(project), [root, child])
        for body in ({"name": "trip"}, {"name": "../bad"}, {"name": "Lost", "parentId": "missing"}):
            with self.assertRaises(HTTPException):
                project_media.create_folder(project, body)
        first, second = project_media.add_items(project, [self.source("a.png"), self.source("b.png")])["items"]
        third = project_media.add_items(project, [self.source("c.png")], child["id"])["items"][-1]
        self.assertEqual(third["folderId"], child["id"])
        project_media.set_cover(project, first["id"])
        project_media.update_item(project, first["id"], {"title": "Edited"})
        project_media.update_item(project, first["id"], {"folderId": child["id"]})
        for folder in (root, child):
            with self.assertRaises(HTTPException):
                project_media.delete_folder(project, folder["id"])
        with self.assertRaises(HTTPException):
            project_media.update_item(project, second["id"], {"folderId": "missing"})
        project_media.reorder_items(project, [third["id"], second["id"], first["id"]])
        items, cover = project_media.album_contents(project)
        self.assertEqual(cover, first["id"])
        self.assertEqual(items[-1]["title"], "Edited")
        self.assertEqual([item["folderId"] for item in items], [child["id"], None, child["id"]])
        for item in (first, third):
            project_media.update_item(project, item["id"], {"folderId": None})
        project_media.delete_folder(project, child["id"])
        project_media.delete_folder(project, root["id"])
        self.assertEqual(project_media.list_folders(project), [])
        self.assertEqual(len(project_media.list_items(project)), 3)

    def test_project_keeps_its_own_media_and_metadata(self):
        self.assertEqual(project_media.list_items(self.project), [])
        photo = self.source("coffee.png")
        video = self.source("seaside.mov", kind="video")
        result = project_media.add_items(self.project, [photo, video, photo])
        self.assertEqual(result["added"], 2)
        first, second = result["items"]
        self.assertEqual(project_media.add_items(self.project, [video, photo])["added"], 0)
        original_photo = project_media.original_path(self.project, first)
        self.assertEqual(original_photo.read_bytes(), photo[1].read_bytes())
        photo[1].unlink()

        settings = dict(first["adjustments"], crop="square", brightness=8)
        revised = project_media.update_item(self.project, first["id"], {
            "title": "  Morning cocoa  ", "caption": "Harbor café\r\nAfter the rain", "style": "playful",
            "adjustments": settings,
        })
        self.assertEqual(revised["title"], "Morning cocoa")
        self.assertEqual(revised["caption"], "Harbor café\nAfter the rain")
        self.assertNotEqual(first["previewUrl"], revised["previewUrl"])
        status, data = read_response(project_media.preview_response(self.project, revised))
        self.assertEqual(status, 200)
        with Image.open(BytesIO(data)) as preview:
            self.assertEqual(preview.size, (40, 40))

        reversed_ids = [second["id"], first["id"]]
        self.assertEqual(project_media.reorder_items(self.project, reversed_ids), [second, revised])
        with self.assertRaises(HTTPException) as conflict:
            project_media.reorder_items(self.project, [first["id"]])
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertEqual(project_media.list_items(self.project), [second, revised])

        with project_media.snapshot(self.project) as (snapshot, cover):
            self.assertIsNone(cover)
            self.assertEqual([item for item, _ in snapshot], [second, revised])
            self.assertEqual(project_media.remove_item(self.project, second["id"]), [revised])
            self.assertEqual(snapshot[0][1].read_bytes(), video[1].read_bytes())
        self.assertEqual(project_media.list_items(self.project), [revised])

    def test_insert_after_active_copy_keeps_batch_order_and_other_folders(self):
        folder = project_media.create_folder(self.project, {"name": "Trail"})["id"]
        a, gap, b, c = [self.source(f"{name}.png") for name in ("a", "gap", "b", "c")]
        first, removed, anchor, last = project_media.add_items(self.project, [a, gap, b, c])["items"]
        project_media.remove_item(self.project, removed["id"])
        anchor = project_media.update_item(self.project, anchor["id"], {"folderId": folder, "caption": "Morning"})
        project_media.set_cover(self.project, last["id"])
        x, y = self.source("x.png"), self.source("y.png")
        result = project_media.add_items(self.project, [b, x, a, y, x], folder, after_item_id=anchor["id"])
        items, cover = project_media.album_contents(self.project)
        self.assertEqual(result, {"added": 2, "items": items})
        self.assertEqual(items[:2] + items[4:], [first, anchor, last])
        self.assertEqual(cover, last["id"])
        self.assertEqual([(i["name"], i["folderId"]) for i in items[2:4]], [("x.png", folder), ("y.png", folder)])
        again = project_media.add_items(self.project, [x, y], after_item_id=first["id"])
        self.assertEqual(again, {"added": 0, "items": items})
        appended = project_media.add_items(self.project, [gap], after_item_id=last["id"])
        self.assertEqual(appended["items"][:-1], items)

    def test_invalid_anchor_or_copy_failure_preserves_existing_order(self):
        first, last = project_media.add_items(self.project, [self.source("a.png"), self.source("b.png")])["items"]
        new = self.source("x.png")
        for anchor, status in (("missing", 409), ([], 400)):
            with self.assertRaises(HTTPException) as error:
                project_media.add_items(self.project, [new], after_item_id=anchor)
            self.assertEqual(error.exception.status_code, status)
        missing = self.source("missing.png")
        missing[1].unlink()
        with self.assertLogs("backend.project_media"), self.assertRaises(HTTPException):
            project_media.add_items(self.project, [new, missing], after_item_id=first["id"])
        self.assertEqual(project_media.list_items(self.project), [first, last])
        self.assertCountEqual([p.name for p in (self.project / "items").iterdir()], [first["id"], last["id"]])
        with project_media.transaction(self.project) as db:
            self.assertEqual(db.execute("SELECT position FROM items ORDER BY position").fetchall(), [(0,), (1,)])

    def test_batch_failure_does_not_publish_partial_copies(self):
        photo = self.source("moss.png")
        other = self.source("fern.png")
        other[1].unlink()
        with patch.object(project_media.LOG, "warning"), self.assertRaises(HTTPException) as failure:
            project_media.add_items(self.project, [photo, other])
        self.assertEqual(failure.exception.status_code, 409)
        self.assertEqual(project_media.list_items(self.project), [])
        self.assertEqual(list((self.project / "items").iterdir()), [])

    def test_photo_overlay_draft_save_and_clear_preserve_the_source(self):
        photo = self.source("forest.png")
        original = photo[1].read_bytes()
        item, = project_media.add_items(self.project, [photo])["items"]
        self.assertIsNone(item["overlay"])
        _, plain = read_response(project_media.preview_response(self.project, item))
        overlay = {"text": "På tur i Ålesund", "icon": "norway", "position": "top-right", "size": "large", "appearance": "paper"}
        saved = project_media.update_item(self.project, item["id"], {"overlay": overlay})
        self.assertEqual(saved["overlay"], overlay)
        self.assertNotEqual(saved["previewUrl"], item["previewUrl"])
        self.assertNotEqual(saved["thumbnailUrl"], item["thumbnailUrl"])
        draft, media_type = project_media.render_draft(self.project, saved, saved["adjustments"], overlay)
        _, preview = read_response(project_media.preview_response(self.project, saved))
        self.assertEqual(media_type, "image/png")
        self.assertEqual(draft, preview)
        with Image.open(BytesIO(plain)) as before, Image.open(BytesIO(preview)) as after:
            left, top, right, bottom = ImageChops.difference(before, after).getbbox()
            self.assertGreater(left, 15)
            self.assertGreaterEqual(top, 2)
            self.assertLessEqual(right, 58)
            self.assertLess(bottom, 20)

        cleared = project_media.update_item(self.project, saved["id"], {"overlay": None})
        self.assertEqual(cleared["previewUrl"], item["previewUrl"])
        self.assertEqual(read_response(project_media.preview_response(self.project, cleared)), (200, plain))
        self.assertEqual(project_media.original_path(self.project, cleared).read_bytes(), original)

    def test_free_caption_position_matches_the_layer_and_baked_preview(self):
        photo = self.source('cove.png')
        item, = project_media.add_items(self.project, [photo])['items']
        overlay = {'text': 'Cove', 'icon': 'heart', 'point': {'x': 700, 'y': 550}}
        saved = project_media.update_item(self.project, item['id'], {'overlay': overlay})
        layers = project_media.render_photo_layers(self.project, saved, saved['adjustments'], saved['overlay'])
        caption = layers['caption']
        self.assertEqual(saved['overlay']['point'], overlay['point'])
        self.assertNotEqual(saved['previewUrl'], item['previewUrl'])
        self.assertGreater(caption['x'], 20)
        self.assertGreater(caption['y'], 13)
        self.assertEqual(caption['x'], caption['margin'] + (60 - 2 * caption['margin'] - caption['width']) * 700 // 1000)
        _, baked = read_response(project_media.preview_response(self.project, saved))
        with (Image.open(BytesIO(b64decode(layers['url'].split(',')[1]))) as base,
              Image.open(BytesIO(b64decode(caption['url'].split(',')[1]))) as badge,
              Image.open(BytesIO(baked)) as exported):
            base.paste(badge, (caption['x'], caption['y']), badge)
            self.assertIsNone(ImageChops.difference(base, exported).getbbox())

    def test_download_edited_photo_keeps_full_dimensions_and_removes_temp_files(self):
        photo, source = self.source('window.png')
        Image.new('RGBA', (1800, 1300), (150, 180, 200, 120)).save(source)
        item, = project_media.add_items(self.project, [(photo, source)])['items']
        saved = project_media.update_item(self.project, item['id'], {'overlay': {'text': 'Postcard', 'icon': 'flower'}})
        response = project_media.download_edited_photo(self.project, saved)
        self.assertIn('window-edited.png', response.headers['Content-Disposition'])
        self.assertEqual(response.media_type, 'image/png')
        status, data = read_response(response)
        self.assertEqual(status, 200)
        with Image.open(BytesIO(data)) as image:
            self.assertEqual(image.size, (1800, 1300))
            self.assertEqual(image.getchannel('A').getextrema(), (120, 255))
        self.assertFalse(response.path.parent.exists())
        self.assertEqual(source.read_bytes(), project_media.original_path(self.project, item).read_bytes())

    def test_invalid_photo_overlays_cannot_change_project_items(self):
        image, video = project_media.add_items(self.project, [self.source("photo.png"), self.source("clip.mov", "video")])["items"]
        for target, overlay in ((image, {"text": "x" * 97}), (image, {"icon": "unknown"}),
                                (image, {"text": "Hi", "point": {"x": 1001, "y": 0}}),
                                (image, {"position": []}), (video, {"text": "Hello"})):
            with self.subTest(target=target["name"], overlay=overlay), self.assertRaises(HTTPException) as error:
                project_media.update_item(self.project, target["id"], {"overlay": overlay})
            self.assertEqual(error.exception.status_code, 400)
        self.assertEqual(project_media.list_items(self.project), [image, video])

    def test_only_a_project_photo_can_be_the_cover_and_removal_clears_it(self):
        self.assertIsNone(project_media.get_cover(self.project))
        photo, clip = project_media.add_items(self.project, [self.source('photo.png'), self.source('clip.mov', 'video')])['items']
        for item_id in (clip['id'], 'another-project-photo'):
            with self.subTest(item_id=item_id), self.assertRaises(HTTPException):
                project_media.set_cover(self.project, item_id)
        self.assertEqual(project_media.set_cover(self.project, photo['id']), photo['id'])
        self.assertEqual(project_media.album_contents(self.project), ([photo, clip], photo['id']))
        project_media.set_cover(self.project, None)
        self.assertIsNone(project_media.get_cover(self.project))
        project_media.set_cover(self.project, photo['id'])
        project_media.remove_item(self.project, photo['id'])
        self.assertEqual(project_media.album_contents(self.project), ([clip], None))

    def test_concurrent_adds_deduplicate_source_copies(self):
        photo = self.source("forest.png")
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(project_media.add_items, self.project, [photo])
            second = workers.submit(project_media.add_items, self.project, [photo])
            results = [first.result(), second.result()]
        self.assertEqual(sorted(result["added"] for result in results), [0, 1])
        self.assertEqual(results[0]["items"], results[1]["items"])
        item, = project_media.list_items(self.project)
        self.assertEqual(list((self.project / "items").iterdir()), [project_media.original_path(self.project, item).parent])

    def test_preview_pruning_waits_for_an_active_response_and_keeps_one_prior(self):
        video = self.source("bird.mov", kind="video")
        item, = project_media.add_items(self.project, [video])["items"]

        def encode(_source, target, settings, **_options):
            target.write_bytes(b"fake MP4 " + bytes([settings["brightness"]]))

        with patch.object(project_media.video_render, "encode", side_effect=encode):
            active = project_media.preview_response(self.project, item)
            old_revision = item["previewUrl"].split("v=")[1]
            for brightness in (5, 10):
                item = project_media.update_item(self.project, item["id"], {
                    "adjustments": dict(item["adjustments"], brightness=brightness),
                })
                response = project_media.preview_response(self.project, item)
                self.assertEqual(read_response(response), (200, b"fake MP4 " + bytes([brightness])))
            self.assertTrue(active.path.is_file())
            old_range = project_media.preview_response(self.project, item, requested_revision=old_revision)
            self.assertEqual(read_response(old_range, [(b"range", b"bytes=9-9")]), (206, b"\x00"))
            self.assertEqual(read_response(active, [(b"range", b"bytes=5-7")]), (206, b"MP4"))
            self.assertFalse(active.path.exists())
            with self.assertRaises(HTTPException) as expired:
                project_media.preview_response(self.project, item, requested_revision=old_revision)
            self.assertEqual(expired.exception.status_code, 404)
        self.assertEqual(len(list(response.path.parent.glob("preview-*.mp4"))), 2)

    def test_stale_render_is_discarded_when_new_adjustments_are_saved(self):
        photo = self.source("lake.png")
        item, = project_media.add_items(self.project, [photo])["items"]
        entered = Event()
        resume = Event()
        write_preview = project_media.write_preview

        def pause_old_render(source, target, state, thumbnail):
            if not state["adjustments"]["brightness"]:
                entered.set()
                self.assertTrue(resume.wait(timeout=5))
            write_preview(source, target, state, thumbnail)

        with patch.object(project_media, "write_preview", side_effect=pause_old_render), ThreadPoolExecutor() as workers:
            running = workers.submit(project_media.preview_response, self.project, item, thumbnail=True)
            try:
                self.assertTrue(entered.wait(timeout=5))
                latest = project_media.update_item(self.project, item["id"], {
                    "adjustments": dict(item["adjustments"], brightness=50),
                })
            finally:
                resume.set()
            response = running.result(timeout=5)

        self.assertIn(latest["thumbnailUrl"].split("v=")[1], response.path.name)
        self.assertEqual(list(response.path.parent.glob("thumbnail-*.png")), [response.path])
        self.assertEqual(read_response(response)[0], 200)
        renamed = project_media.update_item(self.project, item["id"], {
            "adjustments": dict(latest["adjustments"], preset="custom"),
        })
        self.assertEqual(latest["thumbnailUrl"], renamed["thumbnailUrl"])

    def test_removing_an_item_waits_for_the_original_download(self):
        source = self.source("rocks.png")
        item, = project_media.add_items(self.project, [source])["items"]
        original = project_media.original_path(self.project, item)
        response = project_media.MediaFileResponse(original)
        self.assertEqual(project_media.remove_item(self.project, item["id"]), [])
        self.assertTrue(original.exists())
        self.assertEqual(read_response(response), (200, source[1].read_bytes()))
        self.assertFalse(original.parent.exists())


if __name__ == "__main__":
    unittest.main()

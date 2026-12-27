import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from starlette.exceptions import HTTPException

from backend import app, sd_cards


class ImportTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(app, "LIBRARY", root / "library"))
        card = sd_cards.SdCard("demo", "Test card", root / "camera")
        self.enterContext(patch.object(sd_cards, "connected_cards", return_value=[card]))
        self.photo = card.root / "DCIM/Camera.jpg"
        self.photo.parent.mkdir(parents=True)
        self.request = SimpleNamespace(
            path_params={"card_id": card.id},
            headers={"content-type": "application/octet-stream"},
            query_params={"path": "DCIM/Camera.jpg"},
        )

    def check(self, digest, **params):
        return json.loads(app.check_import(SimpleNamespace(query_params={"digest": digest, **params})).body)

    def test_repeat_checks_content_before_staging_and_keeps_metadata(self):
        Image.new("RGB", (16, 8), "green").save(self.photo)
        self.assertEqual(json.loads(app.list_sd_media(self.request).body)[0]["size"], self.photo.stat().st_size)
        digest = json.loads(app.import_sd_media(self.request).body)["item"]["id"]
        folder = app.create_folder({"name": "Trip"})["id"]
        app.move_to_folder({"itemIds": [digest], "folderId": folder})
        app.apply_media_labels([digest], "tag", "add", "Sky")
        self.photo.rename(self.photo.with_name("Renamed.jpg"))
        self.request.query_params.update(path="DCIM/Renamed.jpg", checkFirst="1")
        with patch.object(app, "import_staging", side_effect=AssertionError("copied a duplicate")):
            repeat = json.loads(app.import_sd_media(self.request).body)
            self.assertEqual(self.check(digest), repeat)
        self.assertTrue(repeat["duplicate"])
        self.assertEqual(repeat["item"]["folderId"], folder)
        self.assertEqual(repeat["item"]["name"], "Camera.jpg")
        self.assertEqual(repeat["item"]["tags"], ["Sky"])

    def test_archived_content_survives_repeat_card_import_and_restore(self):
        Image.new("RGB", (18, 12), "yellow").save(self.photo)
        original = json.loads(app.import_sd_media(self.request).body)["item"]
        key = original["id"]
        app.apply_archive({"itemIds": [key], "archived": True})
        self.photo.rename(self.photo.with_name("Copy.jpg"))
        self.request.query_params.update(path="DCIM/Copy.jpg", checkFirst="1")
        with patch.object(app, "import_staging", side_effect=AssertionError("duplicate copied")):
            duplicate = json.loads(app.import_sd_media(self.request).body)
            self.assertEqual(self.check(key), duplicate)
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["item"], dict(original, archived=True))
        self.assertEqual(json.loads(app.list_media(None).body), [duplicate["item"]])
        app.apply_archive({"itemIds": [key], "archived": False})
        self.assertEqual(json.loads(app.list_media(None).body), [original])

    def test_same_name_and_size_with_changed_bytes_is_new(self):
        self.photo = self.photo.with_suffix(".mp4")
        self.request.query_params.update(path="DCIM/Camera.mp4", checkFirst="1")
        for marker in (b"a", b"b"):
            data = bytes(1024 * 1024) + marker + bytes(1024 * 1024)
            self.photo.write_bytes(data)
            response = app.import_sd_media(self.request)
            self.assertEqual(response.status_code, 201)
            digest = hashlib.sha256(data).hexdigest()
            self.assertEqual((app.LIBRARY / digest / "original.mp4").read_bytes(), data)
        self.assertEqual(len(list(app.media_records())), 2)

    def test_check_revalidates_folder_and_item(self):
        Image.new("RGB", (16, 8), "blue").save(self.photo)
        digest = json.loads(app.import_sd_media(self.request).body)["item"]["id"]
        with self.assertRaises(HTTPException) as error:
            self.check(digest, folderId="a" * 32)
        self.assertEqual(error.exception.status_code, 404)
        with self.assertRaises(HTTPException) as error:
            self.check("../" + digest)
        self.assertEqual(error.exception.status_code, 400)
        app.delete_library_entries({"itemIds": [digest], "folderId": None})
        self.assertIsNone(self.check(digest))
        self.request.query_params["checkFirst"] = "1"
        self.assertEqual(app.import_sd_media(self.request).status_code, 201)

    def test_jpeg_thumbnail_applies_orientation_once_and_preserves_original(self):
        exif = Image.Exif()
        exif[274] = 6
        image = Image.new("RGB", (2400, 1200), "red")
        image.paste("blue", (1200, 0, 2400, 1200))
        image.save(self.photo, exif=exif)
        item = json.loads(app.import_sd_media(self.request).body)["item"]
        directory = app.LIBRARY / item["id"]
        with Image.open(directory / "thumbnail.jpg") as thumbnail:
            self.assertEqual(thumbnail.size, (120, 240))
            self.assertGreater(thumbnail.getpixel((60, 20))[0], 220)
            self.assertGreater(thumbnail.getpixel((60, 220))[2], 220)
            self.assertEqual(thumbnail.getexif().get(274, 1), 1)
        self.assertEqual((directory / "original.jpg").read_bytes(), self.photo.read_bytes())

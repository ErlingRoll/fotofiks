import hashlib
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image
from starlette.exceptions import HTTPException

from backend import app


class LibraryFoldersTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.enterContext(patch.object(app, "LIBRARY", Path(temporary.name) / "media"))

    def import_photo(self, name, color, folder_id=None):
        with app.import_staging() as staged:
            original = staged / "original.png"
            Image.new("RGB", (12, 8), color).save(original)
            data = original.read_bytes()
            response = app.import_result(staged, hashlib.sha256(data).hexdigest(), name, ".png", len(data), folder_id)
        return json.loads(response.body)

    def media(self):
        return {item["id"]: item for item in json.loads(app.list_media(None).body)}

    def test_persists_nested_folders_and_validates_parent_and_name(self):
        self.assertEqual(json.loads(app.list_library_folders(None).body), [])
        parent = app.create_folder({"name": "  Weekend  "})
        child = app.create_folder({"name": "Weekend", "parentId": parent["id"]})
        self.assertEqual(parent["name"], "Weekend")
        self.assertIsNone(parent["parentId"])
        self.assertEqual(child["parentId"], parent["id"])
        self.assertCountEqual(json.loads(app.list_library_folders(None).body), [parent, child])
        for payload, status in [
            ({"name": "../Walk"}, 400),
            ({"name": "Walk", "parentId": []}, 400),
            ({"name": "Walk", "parentId": "0" * 32}, 404),
            ({"name": "weekend"}, 409),
        ]:
            with self.subTest(payload=payload), self.assertRaises(HTTPException) as error:
                app.create_folder(payload)
            self.assertEqual(error.exception.status_code, status)

    def test_concurrent_creation_has_one_winner(self):
        def create():
            try:
                app.create_folder({"name": "Weekend"})
            except HTTPException as error:
                return error.status_code
            return 201

        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertCountEqual([future.result() for future in [workers.submit(create), workers.submit(create)]], [201, 409])
        self.assertEqual(len(json.loads(app.list_library_folders(None).body)), 1)

    def test_legacy_files_and_folder_imports_can_move_without_changing_originals(self):
        destination = app.create_folder({"name": "Walk"})["id"]
        legacy = self.import_photo("legacy.png", "blue")["item"]
        item = self.import_photo("walk.png", "green", destination)["item"]
        legacy_manifest = app.LIBRARY / legacy["id"] / "item.json"
        manifest = json.loads(legacy_manifest.read_text(encoding="utf-8"))
        manifest.pop("folderId")
        legacy_manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertIsNone(self.media()[legacy["id"]]["folderId"])
        self.assertEqual(self.media()[item["id"]]["folderId"], destination)

        with self.assertRaises(HTTPException):
            app.move_to_folder({"itemIds": [legacy["id"], "0" * 64], "folderId": destination})
        self.assertIsNone(self.media()[legacy["id"]]["folderId"])

        app.move_to_folder({"itemIds": [legacy["id"]], "folderId": destination})
        duplicate = self.import_photo("same.png", "blue")
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["item"]["folderId"], destination)

        app.move_to_folder({"itemIds": [legacy["id"], item["id"]], "folderId": None})
        self.assertEqual({media["folderId"] for media in self.media().values()}, {None})
        self.assertEqual(app.read_item(app.LIBRARY / item["id"])["folderId"], destination)
        self.assertEqual(json.loads(legacy_manifest.read_text(encoding="utf-8")), manifest)

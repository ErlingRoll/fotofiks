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

    def test_cannot_delete_current_folder_or_ancestor_and_can_trash_a_child_subtree(self):
        parent = app.create_folder({"name": "Walks"})
        child = app.create_folder({"name": "Coast", "parentId": parent["id"]})
        grandchild = app.create_folder({"name": "Birds", "parentId": child["id"]})
        photo = self.import_photo("birds.png", "blue", grandchild["id"])["item"]
        outside = self.import_photo("kept.png", "green", child["id"])["item"]
        app.move_to_folder({"itemIds": [outside["id"]], "folderId": None})

        for folder_id in [parent["id"], child["id"]]:
            with self.subTest(folder_id=folder_id), self.assertRaises(HTTPException) as error:
                app.delete_library_entries({"folderId": child["id"]}, folder_id)
            self.assertEqual(error.exception.status_code, 409)
        self.assertCountEqual(self.media(), [photo["id"], outside["id"]])

        result = app.delete_library_entries({"folderId": parent["id"]}, child["id"])
        self.assertCountEqual(result["folderIds"], [child["id"], grandchild["id"]])
        self.assertEqual(result["itemIds"], [photo["id"]])
        self.assertEqual(json.loads(app.list_library_folders(None).body), [parent])
        self.assertEqual(list(self.media()), [outside["id"]])
        trashed, = (app.LIBRARY / ".trash").iterdir()
        self.assertTrue((trashed / photo["id"] / "original.png").is_file())

    def test_archive_is_atomic_and_preserves_folder_tags_and_existing_copies(self):
        folder = app.create_folder({"name": "Island"})["id"]
        photos = [self.import_photo(color + ".png", color, folder)["item"] for color in ("blue", "green")]
        ids = [p["id"] for p in photos]
        projects = app.LIBRARY / ".projects"
        project = projects / app.project_edits.create_project(projects, "Lake")["id"]
        copies = app.add_project_items(project, ids)["items"]
        app.apply_media_labels(ids, "tag", "add", "Lake")
        before = self.media()
        for invalid in ({"itemIds": ids, "archived": "false"}, {"itemIds": ids + ["0" * 64], "archived": True}):
            with self.assertRaises(HTTPException):
                app.apply_archive(invalid)
            self.assertEqual(self.media(), before)
        app.apply_archive({"itemIds": ids, "archived": True})
        self.assertEqual(app.project_media.list_items(project), copies)
        self.assertTrue(all(item["archived"] for item in self.media().values()))
        with self.assertRaises(HTTPException):
            app.delete_library_entries({"folderId": None}, folder)
        duplicate = self.import_photo("new-name.png", "blue")
        self.assertTrue(duplicate["duplicate"])
        self.assertTrue(duplicate["item"]["archived"])
        app.apply_archive({"itemIds": ids, "archived": False})
        self.assertEqual(self.media(), before)

    def test_batch_location(self):
        ids = [self.import_photo(color + ".png", color)["item"]["id"] for color in ("blue", "green")]
        point = {"lat": 0, "lng": -12.34}
        app.apply_location({"itemIds": ids, "location": point})
        self.assertEqual(self.import_photo("again.png", "green")["item"]["location"], point)
        app.apply_media_labels(ids, "tag", "add", "Travel")
        for invalid in [False, {}, {"lat": True, "lng": 1}, {"lat": 91, "lng": 0}, {"lat": 1, "lng": -181}]:
            with self.assertRaises(HTTPException):
                app.apply_location({"itemIds": ids, "location": invalid})
        with self.assertRaises(HTTPException):
            app.apply_location({"itemIds": ids + ["0" * 64], "location": None})
        self.assertEqual([item["location"] for item in self.media().values()], [point, point])
        app.apply_location({"itemIds": ids, "location": None})
        for item in self.media().values():
            self.assertIsNone(item.get("location"))
            self.assertEqual(item["tags"], ["Travel"])

    def test_trashing_files_checks_location_and_clears_organization_before_reimport(self):
        folder = app.create_folder({"name": "Walks"})["id"]
        first = self.import_photo("first.png", "blue")["item"]
        second = self.import_photo("second.png", "green", folder)["item"]
        ids = [first["id"], second["id"]]
        app.move_to_folder({"itemIds": [first["id"]], "folderId": folder})
        app.apply_location({"itemIds": ids, "location": {"lat": 60, "lng": 10}})
        app.apply_media_labels(ids, "tag", "add", "Travel")
        with self.assertRaises(HTTPException) as error:
            app.delete_library_entries({"folderId": None, "itemIds": ids})
        self.assertEqual(error.exception.status_code, 409)
        self.assertCountEqual(self.media(), ids)
        self.assertEqual(app.delete_library_entries({"folderId": folder, "itemIds": ids})["itemIds"], ids)
        self.assertEqual(self.media(), {})

        reimported = self.import_photo("again.png", "blue")
        self.assertFalse(reimported["duplicate"])
        self.assertIsNone(reimported["item"].get("location"))
        self.assertEqual(reimported["item"]["id"], first["id"])
        self.assertIsNone(self.media()[first["id"]]["folderId"])
        self.assertEqual(self.media()[first["id"]]["tags"], [])

    def test_a_failed_trash_move_rolls_back_other_moves_and_keeps_the_folder(self):
        folder = app.create_folder({"name": "Walks"})["id"]
        first = self.import_photo("first.png", "blue", folder)["item"]
        second = self.import_photo("second.png", "green", folder)["item"]
        rename = Path.rename

        def fail_on_second(directory, target):
            if directory == app.LIBRARY / second["id"]:
                raise PermissionError("File is in use")
            return rename(directory, target)

        with patch.object(Path, "rename", fail_on_second), patch.object(app.LOG, "warning"):
            with self.assertRaises(HTTPException) as error:
                app.delete_library_entries({"folderId": folder, "itemIds": [first["id"], second["id"]]})
        self.assertEqual(error.exception.status_code, 409)
        self.assertCountEqual(self.media(), [first["id"], second["id"]])
        self.assertEqual(list((app.LIBRARY / ".trash").iterdir()), [])
        self.assertEqual(len(json.loads(app.list_library_folders(None).body)), 1)

    def test_rollback_keeps_recovering_files_when_one_is_locked(self):
        first = self.import_photo("first.png", "blue")["item"]
        locked = self.import_photo("locked.png", "green")["item"]
        last = self.import_photo("last.png", "red")["item"]
        rename = Path.rename

        def fail_trash_and_restore(directory, target):
            if directory.name == last["id"] or (directory.name == locked["id"] and target.parent == app.LIBRARY):
                raise PermissionError("File is in use")
            return rename(directory, target)

        with patch.object(Path, "rename", fail_trash_and_restore), patch.object(app.LOG, "warning"):
            with self.assertRaises(HTTPException) as error:
                app.delete_library_entries({"folderId": None, "itemIds": [first["id"], locked["id"], last["id"]]})
        self.assertEqual(error.exception.status_code, 409)
        self.assertIn("Fotofix’s trash", error.exception.detail)
        self.assertCountEqual(self.media(), [first["id"], last["id"]])
        trashed, = (app.LIBRARY / ".trash").iterdir()
        self.assertTrue((trashed / locked["id"] / "original.png").is_file())
        self.assertTrue((trashed / "deleted.json").is_file())

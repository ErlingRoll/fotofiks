import asyncio
import json
import os
import unittest
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from PIL import Image
from starlette.exceptions import HTTPException

from backend import navi, navi_plan, project_edits, project_media


class NaviTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.project = root / project_edits.create_project(root, "Coast")["id"]
        image = root / "Morning.png"
        exif = Image.Exif()
        exif[270] = "private"
        Image.new("RGB", (1000, 500), "tomato").save(image, exif=exif)
        video = root / "Trip.mov"
        video.write_bytes(b"test video")
        sources = [({"id": file.stem, "name": file.name, "extension": file.suffix,
                     "kind": kind, "size": file.stat().st_size}, file)
                   for file, kind in ((image, "image"), (video, "video"))]
        self.items = project_media.add_items(self.project, sources)["items"]
        self.photo, self.video = self.items
        self.request = AsyncMock()
        self.request.is_disconnected.return_value = False
        self.enterContext(patch.dict(os.environ, FOTOFIX_NAVI_URL="https://navi.example.ts.net/"))

    def ask(self, **body):
        return asyncio.run(navi.suggest(self.project, {"prompt": "Tell a story", **body}, self.request))

    def test_uses_only_configured_https_tailscale_host(self):
        self.assertEqual(navi.configured_host(), "navi.example.ts.net")
        for value in ("", "https://attacker.invalid", "http://navi.example.ts.net",
                      "https://a.b.ts.net@other.com", "https://x.com/a.b.ts.net", "https://a.b.ts.net:65536"):
            with patch.dict(os.environ, FOTOFIX_NAVI_URL=value), self.assertRaises(HTTPException):
                navi.configured_host()

    @patch("backend.navi.HTTPSConnection")
    def test_no_redirects_or_response_details_passed_through(self, connection):
        response = connection.return_value.getresponse.return_value
        for status in (301, 403, 409, 500, 200):
            response.status = status
            response.read.return_value = b'{"error":"private details"}'
            with self.assertRaises(HTTPException) as error:
                navi.exchange(navi.configured_host(), "/api/chat", {"prompt": "test"})
            self.assertNotIn("private details", error.exception.detail)
        self.assertEqual(connection.call_count, 5)
        self.assertEqual(connection.return_value.request.call_args.kwargs["headers"]["Origin"],
                         "https://navi.example.ts.net")

    @patch("backend.navi.asyncio.sleep", new_callable=AsyncMock)
    @patch("backend.navi.exchange")
    def test_saved_chat_polls_own_id_without_sending_media_by_default(self, exchange, sleep):
        calls = []

        def respond(host, path, data=None):
            calls.append(path)
            if data:
                self.assertFalse(any(data[key] for key in ("use_device_worker", "full_access", "image_generation")))
                self.assertNotIn("image", data)
                self.assertIn("Morning.png", data["prompt"])
                self.assertNotIn(self.photo["id"], data["prompt"])
                self.assertNotIn(str(self.project), data["prompt"])
                return {"id": data["id"]}
            if len(calls) == 2:
                return {"activity": "Thinking", "preview": "incomplete"}
            return {"reply": '{"edits":{"1":{"title":"Sunrise"}}}'}

        exchange.side_effect = respond
        plan = self.ask(items=self.items, coverItemId=None)
        request_id = exchange.call_args_list[0].args[2]["id"]
        self.assertEqual(calls, ["/api/chat", *["/api/native/reply/" + request_id] * 2])
        self.assertEqual(plan["changes"], {self.photo["id"]: {"title": "Sunrise"}})
        self.assertEqual(project_media.list_items(self.project), self.items)

    @patch("backend.navi.saved_reply", new_callable=AsyncMock)
    def test_individual_draft_preserves_other_edits_and_optional_image_is_resized(self, saved):
        saved.return_value = '```json\n{"edits":{"1":{"adjustments":{"warmth":9},"overlay":{"icon":"heart"}}}}\n```'
        draft = {"title": "Unsaved", "adjustments": dict(self.photo["adjustments"], contrast=25),
                 "overlay": {"text": "Greetings", "point": {"x": 320, "y": 500}}}
        plan = self.ask(itemId=self.photo["id"], draft=draft, includePreview=True)
        patch_data = plan["changes"][self.photo["id"]]
        self.assertEqual(patch_data["adjustments"]["contrast"], 25)
        self.assertEqual(patch_data["adjustments"]["preset"], "custom")
        self.assertEqual(patch_data["overlay"]["point"], draft["overlay"]["point"])
        data = saved.call_args.args[1]
        self.assertIn("Unsaved", data["prompt"])
        self.assertNotIn("Trip.mov", data["prompt"])
        with Image.open(BytesIO(b64decode(data["image"]["data"]))) as preview:
            self.assertEqual(preview.size, (960, 480))
            self.assertEqual(preview.format, "JPEG")
            self.assertFalse(preview.getexif())
        self.assertEqual(project_media.list_items(self.project), self.items)

    @patch("backend.navi.saved_reply", new_callable=AsyncMock)
    def test_stale_selection_or_cancel_does_not_send(self, saved):
        with self.assertRaises(HTTPException):
            self.ask(items=self.items[::-1])
        with self.assertRaises(HTTPException):
            self.ask(items=self.items, includePreview="true")
        self.request.is_disconnected.return_value = True
        with self.assertRaises(HTTPException):
            self.ask(items=self.items, includePreview=True)
        saved.assert_not_awaited()

    def test_preserves_whole_album_within_prompt_budget(self):
        items = [dict(self.photo, name=f"pic{i}.jpg", caption="x" * 1000) for i in range(150)]
        prompt = navi_plan.prompt_for("Arrange these", items, None, False, False)
        self.assertLessEqual(len(prompt), 16000)
        self.assertIn("pic149.jpg", prompt)
        with self.assertRaises(HTTPException):
            navi_plan.prompt_for("Arrange", items * 4, None, False, False)

    def test_rejects_incomplete_or_unsupported_plans(self):
        for bad in ({"order": [1]}, {"order": [2, 2]}, {"order": [True, 2]}, {"cover": 2},
                    {"edits": {"3": {}}}, {"edits": {"1": {"folderId": None}}},
                    {"edits": {"2": {"overlay": {"text": "bad"}}}},
                    {"edits": {"2": {"adjustments": {"crop": "square"}}}},
                    {"all": {"adjustments": {"warmth": 120}}}, {"all": {"caption": "x" * 1001}},
                    {"edits": {"1": {"overlay": {"position": "above"}}}}, {"order": [1, 2], "delete": 1}):
            with self.subTest(bad=bad), self.assertRaises(HTTPException):
                navi_plan.parse_reply(json.dumps(bad), self.items, None, False)
        with self.assertRaises(HTTPException):
            navi_plan.parse_reply('{"cover":1}', [self.photo], None, True)
        self.assertFalse(navi_plan.parse_reply("What tone?", self.items, None, False)["changes"])

    def test_atomic_plan_and_undo_preserve_folders_and_reject_stale_requests(self):
        folder = project_media.create_folder(self.project, {"name": "First day"})
        project_media.update_item(self.project, self.photo["id"], {"folderId": folder["id"]})
        items = project_media.list_items(self.project)
        reply = {"order": [2, 1], "cover": 1, "all": {"adjustments": {"warmth": 20}},
                 "edits": {"2": {"adjustments": {"contrast": 5}, "title": "Morning"}}}
        plan = navi_plan.parse_reply(json.dumps(reply), items, None, False)
        result = navi_plan.apply_plan(self.project, plan)
        self.assertEqual(project_media.album_contents(self.project), (result["items"], self.photo["id"]))
        video, photo = result["items"]
        self.assertEqual(video["title"], "Morning")
        self.assertEqual(video["adjustments"]["warmth"], 20)
        self.assertEqual(video["adjustments"]["contrast"], 5)
        self.assertEqual(photo["folderId"], folder["id"])
        with self.assertRaises(HTTPException) as stale:
            navi_plan.apply_plan(self.project, plan)
        self.assertEqual(stale.exception.status_code, 409)
        navi_plan.apply_plan(self.project, result["undo"])
        self.assertEqual(project_media.album_contents(self.project), (items, None))
        project_media.update_item(self.project, self.photo["id"], {"caption": "A later edit"})
        with self.assertRaises(HTTPException):
            navi_plan.apply_plan(self.project, plan)

    def test_invalid_cover_after_edits_rolls_back_every_change(self):
        plan = navi_plan.parse_reply('{"order":[2,1],"all":{"title":"Spring"}}', self.items, None, False)
        plan["coverItemId"] = self.video["id"]
        with self.assertRaises(HTTPException):
            navi_plan.apply_plan(self.project, plan)
        self.assertEqual(project_media.album_contents(self.project), (self.items, None))

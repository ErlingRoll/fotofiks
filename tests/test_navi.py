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

from backend import navi, navi_plan, navi_preview, navi_style, project_edits, project_media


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
    def test_rejects_non_project_actions_before_connecting(self, connection):
        thread = "navi-4041e329-bd93-4571-9a24-70d109a3383c"
        message = "b873c2f1-f455-47ad-a782-fb07b6294481"
        for payload in (
            {"prompt": "test", "id": message},
            {"create": "navi", "name": "Other"},
            {"create": "navi", "name": "Other", "project_id": "Main"},
            {"thread": "Main", "message_id": message, "prompt": "test"},
            {"thread": "Main", "lookup_message_id": message},
            {"thread": thread[5:], "prompt": "test", "message_id": message},
            {"thread": thread, "saved_archived": True},
            {"thread": thread, "prompt": "test", "message_id": message, "full_access": True},
        ):
            with self.subTest(fields=payload.keys()), self.assertRaises(HTTPException):
                navi.exchange(navi.configured_host(), payload)
        connection.assert_not_called()

    @patch("backend.navi.asyncio.sleep", new_callable=AsyncMock)
    @patch("backend.navi.HTTPSConnection")
    def test_transport_only_posts_to_named_chat_including_lost_reply(self, connection, sleep):
        thread = "navi-4041e329-bd93-4571-9a24-70d109a3383c"
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.side_effect = [
            json.dumps({"thread": thread}).encode(), TimeoutError(),
            json.dumps({"state": "done", "reply": '{"message":"Looks good."}'}).encode(),
        ]
        self.ask(items=self.items, includePreview=False)
        calls = connection.return_value.request.call_args_list
        self.assertEqual([call.args for call in calls], [("POST", "/api/codex-chats")] * 3)
        create, sent, recovered = [json.loads(call.kwargs["body"]) for call in calls]
        self.assertEqual(create["project_id"], self.project.name)
        self.assertEqual(sent["thread"], thread)
        self.assertEqual(recovered, {"thread": thread, "lookup_message_id": sent["message_id"]})

    @patch("backend.navi.HTTPSConnection")
    def test_no_redirects_or_response_details_passed_through(self, connection):
        response = connection.return_value.getresponse.return_value
        for status in (301, 403, 409, 500, 200):
            response.status = status
            response.read.return_value = b'{"error":"private details"}'
            with self.assertRaises(HTTPException) as error:
                navi.exchange(navi.configured_host(), navi.ProjectChat(navi.configured_host(), self.project).creation())
            self.assertNotIn("private details", error.exception.detail)
        self.assertEqual(connection.call_count, 5)
        self.assertEqual(connection.return_value.request.call_args.kwargs["headers"]["Origin"],
                         "https://navi.example.ts.net")

    @patch("backend.navi.asyncio.sleep", new_callable=AsyncMock)
    @patch("backend.navi.exchange")
    def test_saved_chat_polls_own_id_without_sending_media_when_disabled(self, exchange, sleep):
        thread = "navi-4041e329-bd93-4571-9a24-70d109a3383c"
        exchange.side_effect = [
            {"thread": thread}, navi.TemporaryError(503, "Lost reply"),
            {"state": "running"}, {"state": "done", "reply": '{"edits":{"1":{"title":"Sunrise"}}}'},
        ]
        plan = self.ask(items=self.items, coverItemId=None, includePreview=False)
        create, data, lookup, poll = [call.args[1] for call in exchange.call_args_list]
        self.assertEqual(create, {"create": "navi", "name": "Fotofiks · Coast", "project_id": self.project.name})
        self.assertEqual(data.keys(), {"thread", "prompt", "message_id"})
        self.assertEqual(data["thread"], thread)
        self.assertIn("Morning.png", data["prompt"])
        self.assertNotIn(self.photo["id"], data["prompt"])
        self.assertNotIn(str(self.project), data["prompt"])
        self.assertEqual(lookup, {"thread": thread, "lookup_message_id": data["message_id"]})
        self.assertEqual(poll, lookup)
        self.assertEqual(plan["changes"], {self.photo["id"]: {"title": "Sunrise"}})
        self.assertEqual(project_media.list_items(self.project), self.items)

    @patch("backend.navi.exchange")
    def test_unsupported_or_non_navi_chat_never_gets_a_prompt_or_image(self, exchange):
        for thread in ("Main", "navi-anything", self.project.name, None):
            exchange.return_value = {"thread": thread}
            with self.assertRaises(HTTPException):
                self.ask(itemId=self.photo["id"], draft={"title": "Sky"})
        self.assertEqual(exchange.call_count, 4)
        for call in exchange.call_args_list:
            self.assertEqual(call.args[1].keys(), {"project_id", "name", "create"})

    @patch("backend.navi.asyncio.sleep", new_callable=AsyncMock)
    @patch("backend.navi.exchange")
    def test_missing_upload_retries_same_id_with_previews_and_utf8_brief(self, exchange, sleep):
        thread = "navi-4041e329-bd93-4571-9a24-70d109a3383c"
        exchange.side_effect = [
            {"thread": thread}, navi.TemporaryError(503, "Lost connection"), {"state": "missing"},
            {"saved": True, "reply": '{"message":"Keep it as is."}'},
        ]
        self.ask(itemId=self.photo["id"], draft={"title": "Sky"}, file={"name": "brief.csv", "text": "天空,light"})
        create, first, lookup, second = [call.args[1] for call in exchange.call_args_list]
        self.assertEqual(first, second)
        self.assertIn("image", first)
        self.assertEqual(b64decode(first["file"]["data"]).decode(), "天空,light")
        self.assertEqual(lookup, {"thread": thread, "lookup_message_id": first["message_id"]})

    @patch("backend.navi.asyncio.sleep", new_callable=AsyncMock)
    @patch("backend.navi.exchange")
    def test_transient_errors_stop_after_three_retries(self, exchange, sleep):
        exchange.side_effect = navi.TemporaryError(503, "offline")
        with self.assertRaises(navi.TemporaryError):
            self.ask(items=self.items, includePreview=False)
        self.assertEqual(exchange.call_count, 4)
        self.assertTrue(all("prompt" not in call.args[1] for call in exchange.call_args_list))

    @patch("backend.navi.exchange")
    def test_invalid_files_stay_local(self, exchange):
        for name, text in (("../photo.md", "A"), ("a.txt", "a" * 15999), ("a.yml", "a\x00"),
                           ("a.zip", "zip"), ("b.txt", "  ")):
            with self.assertRaises(HTTPException):
                self.ask(itemId=self.photo["id"], draft={"title": "Sky"}, file={"name": name, "text": text})
        exchange.assert_not_called()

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
        data = saved.call_args_list[0].args[1]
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

    @patch("backend.navi.saved_reply", new_callable=AsyncMock)
    def test_photography_review_uses_rendered_draft_and_preserves_snapshot(self, saved):
        navi_style.preferences(self.project, {"notes": "Soft light", "direction": "Deep blues", "learning": True})
        saved.side_effect = [
            '{"message":"Lift the shadows","edits":{"1":{"adjustments":{"brightness":35},"title":"Sunrise"}}}',
            '{"message":"Whites clipped. I backed off.","edits":{"1":{"adjustments":{"brightness":12}}}}',
        ]
        plan = self.ask(itemId=self.photo["id"], draft={"title": "Early"})
        first, second = [call.args[1] for call in saved.call_args_list]
        for data in (first, second):
            self.assertIn(navi_plan.SKILL, data["prompt"])
            self.assertIn("Soft light", data["prompt"])
            self.assertIn("Deep blues", data["prompt"])
            self.assertIn('"readings"', data["prompt"])
            self.assertLess(len(data["prompt"]), 16000)
        self.assertIn('"brightness":35', second["prompt"])
        with Image.open(BytesIO(b64decode(second["image"]["data"]))) as pair:
            self.assertGreater(pair.getpixel((1450, 200))[1], pair.getpixel((480, 200))[1])
            self.assertFalse(pair.getexif())
        key = self.photo["id"]
        self.assertEqual(plan["changes"][key]["title"], "Sunrise")
        self.assertEqual(plan["changes"][key]["adjustments"]["brightness"], 12)
        self.assertEqual(plan["reviewStatus"], "refined")
        self.assertNotEqual(*plan["comparisons"][key])
        self.assertEqual(project_media.list_items(self.project), self.items)
        self.assertFalse(navi_style.preferences(self.project)["lessons"])

    @patch("backend.navi.saved_reply", new_callable=AsyncMock)
    def test_album_review_numbers_follow_proposed_sequence_and_undo_reverses_learning(self, saved):
        saved.side_effect = [
            '{"order":[2,1],"cover":1,"all":{"adjustments":{"warmth":24}}}',
            '{"message":"Cool the first shot","edits":{"1":{"adjustments":{"warmth":5}}}}',
        ]
        with patch("backend.video_render.poster", return_value=project_media.original_path(
                self.project, self.photo).read_bytes()):
            plan = self.ask(items=self.items, coverItemId=None)
        self.assertEqual(saved.await_count, 2)
        second = saved.call_args.args[1]
        self.assertLess(second["prompt"].index("Trip.mov"), second["prompt"].index("Morning.png"))
        self.assertIn("image", second)
        self.assertEqual(plan["coverItemId"], self.photo["id"])
        self.assertEqual(plan["changes"][self.video["id"]]["adjustments"]["warmth"], 5)
        self.assertEqual(plan["changes"][self.photo["id"]]["adjustments"]["warmth"], 24)
        self.assertFalse(navi_style.preferences(self.project)["lessons"])
        result = navi_plan.apply_plan(self.project, plan)
        self.assertEqual(result["items"][0]["id"], self.video["id"])
        self.assertIn("warmth", navi_style.preferences(self.project)["albumLook"])
        saved.side_effect = None
        saved.return_value = '{"message":"I would keep the palette."}'
        self.ask(itemId=self.photo["id"], draft={}, includePreview=False)
        self.assertIn("latest approved look in this project", saved.call_args.args[1]["prompt"])
        navi_plan.apply_plan(self.project, result["undo"])
        self.assertEqual(project_media.album_contents(self.project), (self.items, None))
        self.assertFalse(navi_style.preferences(self.project)["lessons"])

    @patch("backend.navi.saved_reply", new_callable=AsyncMock)
    def test_no_preview_or_no_change_skips_second_turn(self, saved):
        saved.return_value = '{"message":"Try a title","edits":{"1":{"title":"Hello"}}}'
        with patch("backend.navi_preview.render") as render:
            self.ask(itemId=self.photo["id"], draft={}, includePreview=False)
            render.assert_not_called()
        self.assertNotIn("image", saved.call_args.args[1])
        self.assertIn(navi_plan.SKILL, saved.call_args.args[1]["prompt"])
        saved.return_value = '{"message":"Keep this photo as it is."}'
        self.assertFalse(self.ask(itemId=self.photo["id"], draft={})["changes"])
        self.assertEqual(saved.await_count, 2)

    @patch("backend.navi.saved_reply", new_callable=AsyncMock)
    def test_failing_review_keeps_valid_first_pass_and_marks_unavailable(self, saved):
        saved.side_effect = ['{"edits":{"1":{"adjustments":{"warmth":8}}}}', '{"order":[2,1]}']
        plan = self.ask(itemId=self.photo["id"], draft={})
        self.assertEqual(plan["reviewStatus"], "unavailable")
        self.assertEqual(plan["changes"][self.photo["id"]]["adjustments"]["warmth"], 8)
        self.assertEqual(project_media.list_items(self.project), self.items)

    def test_image_readings_distinguish_clipping_and_detail(self):
        flat = Image.new("RGB", (40, 40), "white")
        self.assertEqual(navi_preview.readings(flat), [255, 0, 100, 255, 255, 255, 0])
        flat.paste("black", (0, 0, 20, 40))
        values = navi_preview.readings(flat)
        self.assertEqual(values[1:3], [50, 50])
        self.assertGreater(values[-1], 0)

    @patch("backend.navi.saved_reply", new_callable=AsyncMock)
    def test_style_is_local_to_library_direction_to_project_and_learning_can_be_paused(self, saved):
        settings = {"notes": "Soft light", "direction": "Coast", "learning": True}
        navi_style.preferences(self.project, settings)
        second = self.project.parent / project_edits.create_project(self.project.parent, "Other")["id"]
        self.assertEqual(navi_style.preferences(second)["notes"], "Soft light")
        self.assertFalse(navi_style.preferences(second)["direction"])
        warm = dict(self.photo["adjustments"], warmth=25)
        navi_plan.reject(self.project, {"changes": {self.photo["id"]: {"adjustments": warm}}})
        project_media.update_item(self.project, self.photo["id"], {
            "adjustments": dict(warm, warmth=8), "naviSuggestion": warm, "caption": "Private family name",
        })
        history = navi_style.preferences(second)["lessons"]
        self.assertIn("25 → 8", history[0])
        self.assertIn("Rejected", history[1])
        self.assertNotIn("Private", str(history))
        self.assertNotIn("Morning.png", str(history))
        saved.return_value = '{"message":"All set"}'
        self.ask(itemId=self.photo["id"], draft={}, includePreview=False)
        self.assertIn("25 → 8", saved.call_args.args[1]["prompt"])
        navi_style.preferences(self.project, dict(settings, learning=False))
        navi_plan.reject(self.project, {"changes": {self.photo["id"]: {"style": "playful"}}})
        self.assertEqual(navi_style.preferences(self.project)["lessons"], history)
        self.ask(itemId=self.photo["id"], draft={}, includePreview=False)
        self.assertNotIn("25 → 8", saved.call_args.args[1]["prompt"])
        navi_style.preferences(self.project, dict(settings, forget=True))
        self.assertFalse(navi_style.preferences(second)["lessons"])

import asyncio
import json
import unittest
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from PIL import Image, ImageDraw
from starlette.exceptions import HTTPException

from backend import navi, navi_plan, navi_selection as selection, navi_style, project_edits, project_media as media, shoot_jobs


send_to_project = navi.saved_reply
THREAD = "navi-d0fe7982-561b-47b9-81e4-bd78a171bd2a"


def picks(*numbers):
    return {"picks": [{"photo": n, "reason": "Light on the petals"} for n in numbers]}


class SelectionTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.library = Path(self.enterContext(TemporaryDirectory()))
        projects = self.library / ".projects"
        self.project = projects / project_edits.create_project(projects, "Garden")["id"]
        self.sources = []
        for i in range(1, 6):
            key = f"{i:064x}"
            directory = self.library / key
            directory.mkdir()
            path = directory / "original.jpg"
            exif = Image.Exif()
            exif[270] = "private"
            Image.new("RGB", (80, 50), (i*45, 90, 140)).save(path, exif=exif)
            item = {"id": key, "name": f"private-{i}.jpg", "extension": ".jpg", "kind": "image",
                    "size": path.stat().st_size}
            (directory / "item.json").write_text(json.dumps(item))
            self.sources.append((item, path))
        self.keys = [item["id"] for item, _ in self.sources]
        self.enterContext(patch.object(selection, "proposals", {}))
        self.enterContext(patch.object(shoot_jobs, "active", None))
        self.enterContext(patch.object(shoot_jobs, "selecting", None))
        self.enterContext(patch.object(navi, "configured_host", return_value="test"))
        self.enterContext(patch.object(navi, "saved_reply", self.answer))
        navi_style.preferences(self.project, {"learning": True, "notes": "Natural", "direction": "At dusk"})
        self.prompts = []
        self.replies = []

    async def answer(self, host, data, request):
        self.prompts.append(data["prompt"])
        with Image.open(BytesIO(b64decode(data["image"]["data"]))) as image:
            self.assertFalse(image.getexif())
        return json.dumps(self.replies.pop(0))

    async def request(self, method="GET", **data):
        req = AsyncMock(method=method, headers={"content-type": "application/json"})
        req.json.return_value = data
        response = await selection.endpoint(req, self.project, self.library)
        return json.loads(response.body)

    async def start(self, mode, **extra):
        items, cover = media.album_contents(self.project)
        return await self.request("POST", mode=mode, brief="Choose for my trip", items=items, coverItemId=cover, **extra)

    async def wait(self):
        await shoot_jobs.selecting.task
        self.assertEqual(self.replies, [])
        return (await self.request())["job"]

    def scene(self, index, shift=0, subject=False):
        picture = Image.new("RGB", (480, 320), "#22557a")
        pen = ImageDraw.Draw(picture)
        for x in range(30, 480, 90):
            pen.rectangle((x + shift, x // 2, x + 60 + shift, 300), fill="#edc466")
        if subject:
            pen.ellipse((195, 155, 268, 237), fill="black")
        picture.save(self.sources[index][1], quality=90)

    async def test_shifted_burst_of_edited_cover_is_skipped_across_folders(self):
        self.scene(0)
        self.scene(1, shift=10)
        folder = media.create_folder(self.project, {"name": "Spring"})
        cover = media.add_items(self.project, self.sources[:1], folder["id"])["items"][0]
        media.update_item(self.project, cover["id"], {
            "adjustments": dict(project_edits.DEFAULT_ADJUSTMENTS, rotation=90)})
        media.set_cover(self.project, cover["id"])
        before = media.album_contents(self.project)
        self.replies = [picks(2), picks(2)]
        await self.start("add", groups=[[self.keys[1]], [self.keys[2]]], maximum=1)
        job = await self.wait()
        self.assertEqual(job["state"], "ready", job["error"])
        self.assertEqual([pick["id"] for pick in job["picks"]], [self.keys[2]])
        self.assertTrue(all("Eligible: [2]" in prompt for prompt in self.prompts))
        self.assertEqual(media.album_contents(self.project), before)

    async def test_changed_subject_gets_locked_edited_reference_in_both_passes(self):
        self.scene(0)
        self.scene(1, subject=True)
        old = media.add_items(self.project, self.sources[:1])["items"][0]
        media.update_item(self.project, old["id"], {
            "adjustments": dict(project_edits.DEFAULT_ADJUSTMENTS, rotation=90)})
        self.replies = [picks(1), picks()]
        with patch.object(selection.shoot_proof, "sheet", wraps=selection.shoot_proof.sheet) as sheet:
            await self.start("add", groups=[[self.keys[1]]])
            job = await self.wait()
        self.assertEqual(job["state"], "ready", job["error"])
        self.assertEqual(job["picks"], [])
        self.assertEqual(len(self.prompts), 2)
        for call, prompt in zip(sheet.call_args_list, self.prompts):
            self.assertEqual(list(call.kwargs["references"]), [1])
            self.assertIn("Existing for", prompt)
            self.assertIn("Eligible: [1]", prompt)
            self.assertNotIn("private-", prompt)
        self.assertFalse(call.kwargs["references"][1].exists())

    async def test_repeat_in_one_format_blocks_both_without_sending(self):
        self.scene(0)
        self.scene(2)
        media.add_items(self.project, self.sources[:1])
        item, path = self.sources[2]
        item["extension"] = ".arw"
        path.rename(path.with_name("raw-preview.jpg"))
        path.with_name("original.arw").write_bytes(b"RAW placeholder")
        path.with_name("item.json").write_text(json.dumps(item))
        await self.start("add", groups=[self.keys[1:3]])
        job = await self.wait()
        self.assertEqual((job["state"], job["picks"], self.prompts), ("ready", [], []))

    async def test_reopen_selection_recovers_unconfirmed_review_without_another_upload(self):
        with patch.object(navi, "saved_reply", send_to_project), patch.object(navi, "exchange") as exchange:
            exchange.side_effect = [
                {"thread": THREAD}, {"saved": True, "reply": json.dumps(picks(2))},
                HTTPException(503, "offline"),
            ]
            start = await self.start("add", groups=[[key] for key in self.keys])
            failed = await self.wait()
            self.assertEqual((failed["state"], failed["saved"], failed["maximum"]), ("failed", 1, None))
            message = exchange.call_args.args[1]["message_id"]
            # Simulate a hard restart with only a running snapshot on disk.
            previous = shoot_jobs.selecting
            previous.state = "running"
            previous.save()
            selection.proposals.clear()
            shoot_jobs.selecting = None
            restored = (await self.request())["job"]
            self.assertEqual(restored["state"], "paused")
            self.assertEqual(restored["id"], start["id"])
            with patch.object(navi, "configured_host", return_value="different"), self.assertRaises(HTTPException):
                await self.request("POST", resume=start["id"])
            exchange.reset_mock()
            exchange.side_effect = [{"thread": THREAD}, {"state": "done", "reply": json.dumps(picks(2))}]
            await self.request("POST", resume=start["id"])
            result = await self.wait()
            self.assertEqual(exchange.call_count, 2)
            self.assertEqual(exchange.call_args.args[1], {"thread": THREAD, "lookup_message_id": message})
            self.assertEqual((result["state"], result["saved"]), ("ready", 2))
            self.assertEqual(result["picks"][0]["id"], self.keys[1])
            selection.proposals.clear()
            self.assertEqual((await self.request())["job"], result)
            await self.request("PATCH", mode="add", id=start["id"], ids=[self.keys[1]])
            selection.proposals.clear()
            self.assertIsNone((await self.request())["job"])

    async def test_resume_retries_a_malformed_correction_without_repeating_earlier_turns(self):
        with patch.object(navi, "saved_reply", send_to_project), patch.object(navi, "exchange") as exchange:
            exchange.side_effect = [
                {"thread": THREAD}, {"saved": True, "reply": json.dumps(picks(1))},
                {"saved": True, "reply": "broken"}, {"saved": True, "reply": "broken again"},
                {"thread": THREAD}, {"saved": True, "reply": json.dumps(picks(1))},
            ]
            job = await self.start("add", groups=[self.keys[:1]])
            self.assertEqual((await self.wait())["state"], "failed")
            await self.request("POST", resume=job["id"])
            self.assertEqual((await self.wait())["state"], "ready")
            self.assertEqual(exchange.call_count, 6)
            self.assertIn("Invalid response", exchange.call_args.args[1]["prompt"])

    async def test_changed_thread_or_project_blocks_resuming_receipts(self):
        with patch.object(navi, "saved_reply", send_to_project), patch.object(navi, "exchange") as exchange:
            exchange.side_effect = [{"thread": THREAD}, HTTPException(503, "offline"),
                                    {"thread": THREAD[:-1] + "f"}]
            job = await self.start("add", groups=[self.keys[:1]])
            await self.wait()
            await self.request("POST", resume=job["id"])
            self.assertIn("original Navi chat", (await self.wait())["error"])
            media.add_items(self.project, self.sources[2:3])
            with self.assertRaises(HTTPException):
                await self.request("POST", resume=job["id"])
            self.assertEqual(exchange.call_count, 3)

    async def test_empty_project_select_review_and_apply_subset(self):
        folder = media.create_folder(self.project, {"name": "Dusk"})
        self.replies = [picks(1, 2, 3), picks(1, 3)]
        await self.start("add", groups=[[k] for k in self.keys], maximum=2)
        job = await self.wait()
        self.assertEqual(job["state"], "ready", job["error"])
        self.assertEqual(len(self.prompts), 2)
        for prompt in self.prompts:
            self.assertIn(navi_plan.SKILL, prompt)
            self.assertIn("At dusk", prompt)
            self.assertIn("Natural", prompt)
            self.assertNotIn("private-", prompt)
            self.assertNotIn(str(self.project), prompt)
        self.assertEqual([p["id"] for p in job["picks"]], [self.keys[0], self.keys[2]])
        for ids in [[], self.keys[:2], [self.keys[0]]*2]:
            with self.assertRaises(HTTPException):
                await self.request("PATCH", id=job["id"], mode="add", ids=ids)
        self.assertEqual(media.list_items(self.project), [])
        saved = await self.request("PATCH", id=job["id"], mode="add", ids=[self.keys[2]], folderId=folder["id"])
        self.assertEqual([(i["sourceId"], i["folderId"]) for i in saved["items"]], [(self.keys[2], folder["id"])])
        self.assertIsNone((await self.request())["job"])
        self.assertTrue(all(path.is_file() for _, path in self.sources))

    async def test_add_reviewed_picks_after_selected_copy_in_proposal_order(self):
        first, last = media.add_items(self.project, self.sources[:2])["items"]
        self.replies = [picks(1, 2), picks(1, 2)]
        await self.start("add", groups=[[key] for key in self.keys[2:]])
        job = await self.wait()
        saved = await self.request("PATCH", id=job["id"], mode="add", ids=self.keys[3:1:-1],
                                   afterItemId=first["id"])
        self.assertEqual([item["sourceId"] for item in saved["items"]],
                         [first["sourceId"], *self.keys[2:4], last["sourceId"]])

    async def test_removal_preserves_originals_other_copies_and_can_restore(self):
        folder = media.create_folder(self.project, {"name": "Night"})
        items = media.add_items(self.project, self.sources, folder["id"])["items"]
        media.update_item(self.project, items[1]["id"], {"title": "Moon", "caption": "Edited copy"})
        media.set_cover(self.project, items[2]["id"])
        video = self.library / "video.mp4"
        video.write_bytes(b"test")
        media.add_items(self.project, [({"id": "clip", "kind": "video", "extension": ".mp4", "size": 4,
                                        "name": video.name}, video)])
        before, cover = media.album_contents(self.project)
        self.sources[1][1].unlink()  # Only the edited project copy remains
        self.replies = [picks(1, 2, 4), picks(2, 4)]
        await self.start("remove")
        job = await self.wait()
        self.assertEqual(job["state"], "ready", job["error"])
        self.assertEqual(media.list_items(self.project), before)
        for key in [self.keys[0], self.keys[2], "clip"]:
            with self.assertRaises(HTTPException):
                await self.request("PATCH", id=job["id"], mode="remove", ids=[key])
        after = await self.request("PATCH", id=job["id"], mode="remove", ids=[self.keys[1], self.keys[3]])
        self.assertEqual(after["items"], [before[0], before[2], before[4], before[5]])
        self.assertEqual(after["coverItemId"], cover)
        self.assertTrue(self.sources[3][1].is_file())
        self.assertEqual((await self.request())["restore"], {"count": 2, "batch": job["id"]})
        restored = await self.request("PUT", batch=job["id"])
        self.assertEqual(restored["items"], before)
        self.assertEqual(restored["coverItemId"], cover)
        self.assertIsNone((await self.request())["restore"])

    async def test_stale_selection_wrong_mode_and_changed_cover_rejected(self):
        self.replies = [picks(1), picks(1)]
        await self.start("add", groups=[[self.keys[0]]])
        job = await self.wait()
        media.add_items(self.project, self.sources[1:])
        with self.assertRaises(HTTPException):
            await self.request("PATCH", id=job["id"], mode="add", ids=self.keys[:1])
        self.replies = [picks(1), picks(1)]
        await self.start("remove")
        job = await self.wait()
        with self.assertRaises(HTTPException):
            await self.request("PATCH", id=job["id"], mode="add", ids=[self.keys[1]])
        media.set_cover(self.project, media.list_items(self.project)[0]["id"])
        with self.assertRaises(HTTPException):
            await self.request("PATCH", id=job["id"], mode="remove", ids=[self.keys[1]])
        self.assertEqual(len(media.list_items(self.project)), 4)

    async def test_invalid_cover_and_review_numbers_fail_closed(self):
        items = media.add_items(self.project, self.sources)["items"]
        media.set_cover(self.project, items[0]["id"])
        for replies in [[picks(1), picks(1)], [picks(2), picks(3), picks(99)], [picks(2, 2), picks(True)]]:
            self.replies = replies
            await self.start("remove")
            job = await self.wait()
            self.assertEqual(job["state"], "failed")
            self.assertEqual(job["picks"], [])
        self.assertEqual(media.list_items(self.project), items)

    async def test_cancel_and_missing_file_never_apply_partial_additions(self):
        start = await self.start("add", groups=[self.keys[:1]])
        await self.request("DELETE", id=start["id"])
        self.assertEqual((await self.wait())["state"], "cancelled")
        self.replies = [picks(1, 2), picks(1, 2)]
        await self.start("add", groups=[[k] for k in self.keys])
        job = await self.wait()
        self.sources[1][1].unlink()
        with self.assertLogs("backend.project_media"), self.assertRaises(HTTPException):
            await self.request("PATCH", id=job["id"], mode="add", ids=self.keys[:2])
        self.assertEqual(media.list_items(self.project), [])

    async def test_empty_result_and_unreadable_files_are_never_removals(self):
        first = media.add_items(self.project, self.sources)["items"][0]
        media.original_path(self.project, first).write_bytes(b"Unreadable image")
        self.replies = [picks()]
        await self.start("remove")
        job = await self.wait()
        self.assertEqual((job["state"], job["picks"], job["skipped"]), ("ready", [], 1))
        self.assertEqual(len(media.list_items(self.project)), 5)

    async def test_raw_pair_only_one_version_can_pass_and_another_project_cannot_apply(self):
        item, path = self.sources[1]
        item["extension"] = ".arw"
        path.rename(path.with_name("raw-preview.jpg"))
        path.with_name("original.arw").write_bytes(b"RAW placeholder")
        path.with_name("item.json").write_text(json.dumps(item))
        self.replies = [picks(1, 2), picks(2), picks(2)]
        await self.start("add", groups=[self.keys[:2]])
        job = await self.wait()
        self.assertEqual([p["id"] for p in job["picks"]], [self.keys[1]])
        other = self.project.parent / project_edits.create_project(self.project.parent, "Second")["id"]
        with patch.object(self, "project", other):
            self.assertIsNone((await self.request())["job"])
            with self.assertRaises(HTTPException):
                await self.request("PATCH", id=job["id"], mode="add", ids=[self.keys[1]])
        result = await self.request("PATCH", id=job["id"], mode="add", ids=[self.keys[1]])
        self.assertEqual(result["items"][0]["extension"], ".arw")

    async def test_restore_when_folder_deleted_and_source_readded(self):
        folder = media.create_folder(self.project, {"name": "Temporary"})
        items = media.add_items(self.project, self.sources[:2], folder["id"])["items"]
        self.replies = [picks(1, 2), picks(1, 2)]
        await self.start("remove")
        job = await self.wait()
        await self.request("PATCH", id=job["id"], mode="remove", ids=self.keys[:2])
        media.delete_folder(self.project, folder["id"])
        new = media.add_items(self.project, self.sources[:1])["items"][0]
        self.assertEqual((await self.request())["restore"]["count"], 1)
        result = await self.request("PUT", batch=job["id"])
        self.assertEqual(result["items"], [new, {**items[1], "folderId": None}])

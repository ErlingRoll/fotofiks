"""Fictional library and isolated project replies only."""
import json
import os
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from PIL import Image
from starlette.exceptions import HTTPException

from backend import library_folders, album_sequence, album_update as update, navi, project_edits, project_media as media, shoot_jobs


class AlbumUpdateTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.library = Path(self.enterContext(TemporaryDirectory()))
        root = self.library / ".projects"
        self.project = root / project_edits.create_project(root, "Fjell")["id"]
        os.utime(self.project / "project.json", (1700000000, 1700000000))
        self.files = []
        for i, hour in enumerate([9, 10, 14, 15, 11, 12, 18], 1):
            folder = self.library / f"{i:064x}"
            folder.mkdir()
            path = folder / "original.jpg"
            exif = Image.Exif()
            exif[36867] = f"2023:01:01 {hour:02d}:00:00"
            Image.new("RGB", (120, 80), (20 * i, 50, 160)).save(path, exif=exif)
            year = 2020 if i <= 4 else 2025
            item = dict(id=folder.name, name=f"{i}.jpg", kind="image", extension=".jpg",
                        size=path.stat().st_size, importedAt=f"{year}-01-0{i}T00:00:00+00:00")
            (folder / "item.json").write_text(json.dumps(item))
            self.files.append((item, path))
        folder = media.create_folder(self.project, {"name": "Vinter"})
        media.add_items(self.project, self.files[:3], folder["id"])
        with media.transaction(self.project) as db:
            for i, item in enumerate(media.load_items(db)):
                item.update(language="nb", palette="sand", layout="pair" if i < 2 else "hero",
                            chapter=["Skogen", "", "Fjellet"][i], caption="Snø", title="Spor")
                item["adjustments"]["warmth"] = 12
                db.execute("UPDATE items SET record=? WHERE id=?", (json.dumps(item), item["id"]))
        self.items = media.list_items(self.project)
        self.cover = media.set_cover(self.project, self.items[2]["id"])
        media.save_album_text(self.project, dict(field="introduction", previous="", value="Helg"))
        self.keys = [i["id"] for i, _ in self.files]
        self.records = [i for i, _ in self.files[:6]]
        self.enterContext(patch.object(update, "jobs", {}))
        self.enterContext(patch.object(shoot_jobs, "active", None))
        self.enterContext(patch.object(shoot_jobs, "selecting", None))
        self.enterContext(patch.object(navi, "configured_host", return_value="test"))
        self.enterContext(patch.object(navi, "saved_reply", self.reply))
        self.prompts = []
        self.picks = [1, 2]
        self.keep = [1, 2]

    async def reply(self, chat, data, request):
        self.assertEqual(chat.project, self.project)
        self.assertTrue(data["image"]["data"])
        prompt = data["prompt"]
        self.prompts.append(prompt)
        if "Photo selection. " in prompt or "Photo review. " in prompt:
            return json.dumps({"picks": [{"photo": n, "reason": "Fjell i sol"} for n in self.picks]})
        self.assertIn("Norwegian Bokmål", prompt)
        if "Development. " in prompt:
            return json.dumps({"edits": {"1": {"caption": "Utsikten", "adjustments": {"contrast": 7}}}})
        if "Technical review. " in prompt:
            return json.dumps({"approved": True, "message": "Skarp"})
        if "Album sequence. " in prompt:
            places = {"1": {"name": "Dalen", "evidence": "Skilt ved elven", "chapter": True}}
            return json.dumps({"keep": self.keep, "places": places})
        self.assertIn("Sequence proof. ", prompt)
        return json.dumps({"verified": [1], "message": "God overgang"})

    async def request(self, method="GET", **body):
        req = AsyncMock(method=method, headers={"content-type": "application/json"}, query_params={})
        req.json.return_value = body
        result = await update.endpoint(req, self.project, self.library, lambda: iter(self.records))
        return json.loads(result.body)

    async def start(self, groups=None):
        await self.request("POST", items=self.items, coverItemId=self.cover,
                           groups=groups if groups is not None else [[key] for key in self.keys[4:6]])
        await shoot_jobs.selecting.task
        return (await self.request())["job"]

    async def test_existing_repeat_skipped_before_development_and_marked_reviewed(self):
        old = media.original_path(self.project, self.items[0])
        picture = Image.linear_gradient("L").resize((240, 180)).convert("RGB")
        picture.save(old, quality=95)
        picture.save(self.files[4][1], quality=80)
        job = await self.start([[self.keys[4]]])
        self.assertEqual(job["state"], "ready", job["error"])
        self.assertEqual((job["picks"], job["reviewed"], self.prompts), ([], [self.keys[4]], []))
        await self.request("PATCH", id=job["id"], ids=[])
        self.assertEqual(media.album_contents(self.project), (self.items, self.cover))
        self.assertEqual([g[0]["id"] for g in (await self.request())["groups"]], [self.keys[5]])

    async def test_merge_between_spreads_preserves_originals_and_new_arrivals(self):
        self.records.extend(dict(self.records[3], id=f"{n:064x}") for n in range(100, 599))
        self.records.append(dict(self.records[5], id="f" * 64, kind="video"))
        groups = (await self.request())["groups"]
        self.assertEqual([g[0]["id"] for g in groups], self.keys[4:6])
        self.keep = [1]
        job = await self.start()
        self.assertEqual(job["state"], "ready", job["error"])
        self.assertEqual(len(self.prompts), 6)
        self.assertEqual(media.list_items(self.project), self.items)
        self.assertEqual([p["offset"] for p in job["picks"]], [2])
        update.jobs.clear()
        self.assertEqual((await self.request())["job"]["picks"], job["picks"])
        self.records.append(self.files[-1][0])
        with self.assertRaises(HTTPException):
            await self.request("PATCH", id=job["id"], ids=[self.keys[5]])
        result = await self.request("PATCH", id=job["id"], ids=[self.keys[4]])
        self.assertEqual(result["added"], 1)
        text = {}
        items, cover = media.album_contents(self.project, text=text)
        self.assertEqual(cover, self.cover)
        self.assertEqual(text["introduction"], "Helg")
        self.assertEqual(items[:2] + items[3:], self.items)
        self.assertEqual(items[2]["adjustments"]["contrast"], 7)
        self.assertEqual(items[2]["caption"], "")
        self.assertEqual(items[2]["chapter"], "Dalen")
        self.assertEqual(items[2]["palette"], "sand")
        self.assertEqual(len(list(self.project.parent.glob("*/project.json"))), 1)
        remaining = (await self.request())["groups"]
        self.assertEqual([g[0]["id"] for g in remaining], self.keys[-1:])

    async def test_legacy_proposal_resumes_only_review_and_drops_unverified_text(self):
        await self.start()
        job = update.current(self.project)
        job.sequenceReviewed = False
        job.skipped = 3
        for i, pick in enumerate(job.picks):
            pick["edit"].update(title="Skyer", caption="Dagens siste lys", chapter="Kveld")
            pick["taken"] = f"2025-04-0{i+1}T16:00:00"
        job.save()
        update.jobs.clear()
        with self.assertRaises(HTTPException):
            await self.request("PATCH", id=job.id, ids=self.keys[4:6])
        with patch.object(navi, "saved_reply", side_effect=HTTPException(503, "offline")):
            await self.request("POST", sequence=job.id)
            await shoot_jobs.selecting.task
        update.jobs.clear()
        failed = (await self.request())["job"]
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["picks"], job.picks)
        replies = [
            {"keep": [1, 2], "places": {"1": {"name": "Dalen", "chapter": True, "evidence": "Uklart skilt"}}},
            {"verified": [], "message": "To dager."},
        ]
        with patch.object(navi, "saved_reply", side_effect=list(map(json.dumps, replies))) as calls:
            await self.request("POST", resume=job.id)
            await shoot_jobs.selecting.task
            self.assertEqual(calls.await_count, 2)
        ready = (await self.request())["job"]
        self.assertTrue(ready["sequenceReviewed"])
        self.assertEqual(ready["skipped"], 3)
        self.assertEqual(ready["reviewed"], job.reviewed)
        edits = [p["edit"] for p in ready["picks"]]
        self.assertEqual([e["chapter"] for e in edits], ["1. april", "2. april"])
        self.assertTrue(all(not e["title"] and not e["caption"] for e in edits))
        self.assertEqual(edits[0]["adjustments"]["contrast"], 7)
        self.assertEqual(media.list_items(self.project), self.items)

    async def test_overlapping_proofs_show_real_transitions_and_day_inside_batch(self):
        photos = []
        paths = {}
        for n in range(1, 29):
            photos.append(dict(id=str(n), edit={"title": "", "caption": "", "layout": "hero"}, offset=3,
                               taken=f"2025-02-{1 if n < 16 else 2:02d}T11:00:00"))
            paths[str(n)] = self.files[0][1]
        replies = [
            {"keep": list(range(1, 24)), "places": {
                "8": {"name": "Fjellby", "evidence": "Skilt", "chapter": True},
                "9": {"name": "Fjellby", "evidence": "Skilt", "chapter": False},
                "10": {"name": "Nordbrua", "evidence": "Skilt", "chapter": False}}},
            {"keep": [25, 26, 27, 28], "places": {}},
            {"verified": [8, 9, 10], "message": "God rytme"},
            {"verified": [], "message": "Fin slutt"},
        ]
        director = update.shoot.Director(update.Update(language="nb"), None, "", 28, {}, update=True)
        with patch.object(navi, "saved_reply", side_effect=list(map(json.dumps, replies))), \
                patch.object(album_sequence.album_book, "proof", wraps=album_sequence.album_book.proof) as proof:
            kept, _ = await album_sequence.review(director, self.project, "Fjell", self.items, photos, paths)
        sheets = [[row["id"] for row in call.args[1]] for call in proof.call_args_list]
        self.assertEqual(sheets[0], ["old 3", *map(str, range(1, 27))])
        self.assertEqual(sheets[1], ["22", "23", "25", "26", "27", "28"])
        self.assertNotIn("24", sheets[2])
        self.assertEqual(sheets[3][-5:], ["23", "25", "26", "27", "28"])
        self.assertEqual([p["edit"]["chapter"] for p in kept if p["edit"]["chapter"]],
                         ["1. februar", "Fjellby", "2. februar"])
        self.assertEqual([p["edit"]["caption"] for p in kept if p["edit"]["caption"]], ["Nordbrua"])

    def test_reject_unknown_numbers_and_prose(self):
        for name in ("Et vakkert sted.", "12.345, 14.234", "En altfor lang tekst uten et stedsnavn"):
            place = {"name": name, "chapter": True, "evidence": "skilt"}
            with self.assertRaises(ValueError):
                album_sequence.parse_plan({"keep": [1], "places": {"1": place}}, {1})
        with self.assertRaises(ValueError):
            album_sequence.parse_plan({"keep": [1, 25], "places": {}}, {25})
        with self.assertRaises(ValueError):
            album_sequence.verify({"verified": [1], "message": "OK"}, {})

    async def test_no_old_outtakes_or_existing_sources_even_if_reimported(self):
        self.records[0] = dict(self.records[0], importedAt=self.records[4]["importedAt"])
        for index in (0, 3):
            with self.assertRaises(HTTPException):
                await self.start([[self.keys[index]]])
        self.assertFalse(self.prompts)
        with patch.object(update, "identity", return_value="same-as-album"):
            self.assertEqual((await self.request())["groups"], [])

    async def test_archive_excludes_imports_from_album_candidates_until_restore(self):
        key = self.keys[4]
        with library_folders.write_transaction(self.library) as db:
            library_folders.set_archived(db, [key], True)
        self.assertEqual([g[0]["id"] for g in (await self.request())["groups"]], [self.keys[5]])
        with self.assertRaises(HTTPException):
            await self.start([[key]])
        self.assertFalse(self.prompts)
        with library_folders.write_transaction(self.library) as db:
            library_folders.set_archived(db, [key], False)
        self.assertEqual(len((await self.request())["groups"]), 2)

    async def test_pair_is_one_candidate_and_late_companion_is_skipped(self):
        self.records[5] = dict(self.records[5], extension=".arw")
        with patch.object(update, "identity", side_effect=lambda item, _: "pair" if item in self.records[4:] else None):
            groups = (await self.request())["groups"]
            self.assertEqual([[f["id"] for f in g] for g in groups], [self.keys[4:6]])
            self.records[4]["importedAt"] = self.records[0]["importedAt"]
            self.assertEqual((await self.request())["groups"], [])

    def test_times_inside_an_existing_pair_do_not_reverse_new_captures(self):
        frames = shoot_jobs.sources(self.library, [[key] for key in self.keys[4:6]], self.library)
        times = [datetime(2025, 1, 1, h) for h in (9, 12, 14, 11, 10)]
        with patch.object(update, "camera_time", side_effect=times):
            positions, _ = update.place(self.project, self.items, [pair[0] for pair in frames])
        self.assertEqual([(gap, [f.number for f in batch]) for gap, batch in positions], [(0, [2]), (2, [1])])

    async def test_gallery_keeps_its_layout_and_missing_dates_go_last(self):
        with media.transaction(self.project) as db:
            for item in media.load_items(db):
                for key in ("chapter", "layout", "palette"):
                    item.pop(key)
                db.execute("UPDATE items SET record=? WHERE id=?", (json.dumps(item), item["id"]))
        self.items = media.list_items(self.project)
        with patch.object(update, "camera_time", return_value=None):
            job = await self.start()
        result = await self.request("PATCH", id=job["id"], ids=self.keys[4:6])
        self.assertEqual(result["items"][:3], self.items)
        self.assertEqual(result["added"], 2)
        self.assertFalse(any("layout" in item for item in result["items"]))

    async def test_header_or_cover_change_blocks_even_mark_reviewed(self):
        self.picks = []
        job = await self.start()
        media.set_cover(self.project, None)
        with self.assertRaises(HTTPException):
            await self.request("PATCH", id=job["id"], ids=[])
        media.set_cover(self.project, self.cover)
        media.save_album_text(self.project, dict(field="introduction", previous="Helg", value="Ferie"))
        with self.assertRaises(HTTPException):
            await self.request("PATCH", id=job["id"], ids=[])
        await self.request("DELETE", id=job["id"])
        self.assertEqual(len((await self.request())["groups"]), 2)

    async def test_manual_caption_change_rolls_back_copies_and_receipts(self):
        job = await self.start()
        media.save_album_text(self.project, dict(field="caption", itemId=self.cover, previous="Snø", value="Sol"))
        before = media.list_items(self.project)
        with self.assertRaises(HTTPException) as error:
            await self.request("PATCH", id=job["id"], ids=self.keys[4:6])
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(media.list_items(self.project), before)
        self.assertEqual(len(list((self.project / "items").iterdir())), 3)
        await self.request("DELETE", id=job["id"])
        self.assertEqual(len((await self.request())["groups"]), 2)

    async def test_concurrent_manual_addition_is_never_overwritten(self):
        job = await self.start()
        before = media.add_items(self.project, self.files[4:5])["items"]
        with self.assertRaises(HTTPException):
            await self.request("PATCH", id=job["id"], ids=self.keys[4:6])
        self.assertEqual(media.list_items(self.project), before)

    async def test_nothing_selected_and_unsubmitted_photos_stay_available(self):
        self.picks = []
        job = await self.start([[self.keys[4]]])
        self.assertEqual(job["state"], "ready")
        self.assertEqual(job["picks"], [])
        await self.request("PATCH", id=job["id"], ids=[])
        self.assertEqual(media.list_items(self.project), self.items)
        self.assertEqual([g[0]["id"] for g in (await self.request())["groups"]], [self.keys[5]])

    async def test_failure_restart_resume_and_deselect_first_in_chapter(self):
        with patch.object(navi, "saved_reply", side_effect=HTTPException(503, "offline")):
            failed = await self.start()
        self.assertEqual(failed["state"], "failed")
        update.jobs.clear()
        await self.request("POST", resume=failed["id"])
        await shoot_jobs.selecting.task
        job = (await self.request())["job"]
        self.assertEqual(job["state"], "ready", job["error"])
        await self.request("PATCH", id=job["id"], ids=[self.keys[5]])
        self.assertEqual(media.list_items(self.project)[2]["chapter"], "Dalen")
        self.assertEqual((await self.request())["groups"], [])

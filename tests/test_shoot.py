import asyncio
import json
import re
import unittest
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

from PIL import Image, ImageChops
from starlette.exceptions import HTTPException

from backend import album_critic, organization
from backend import (album_export, develop, navi, navi_plan, navi_style, project_edits, project_media,
                     shoot, shoot_jobs, shoot_proof)


def design(*rows):
    return {"title": "Summer", "palette": "sand", "typography": "serif", "message": "Keep greens muted.",
            "cover": rows[0][0], "spreads": [{"photos": row, "chapter": "Home" if not i else ""}
                                            for i, row in enumerate(rows)]}


APPROVE = {"approved": True, "message": "The first and last greens match."}


class ShootTest(unittest.TestCase):
    def setUp(self):
        self.library = Path(self.enterContext(TemporaryDirectory()))
        self.projects = self.library / ".projects"
        self.projects.mkdir()
        self.groups = [[self.source(i)] for i in range(1, 4)]
        self.job = shoot_jobs.Job()
        self.prompts = []

    def source(self, i, ext=".jpg"):
        key = f"{i:064x}"
        directory = self.library / key
        directory.mkdir()
        photo = directory / ("original" + ext)
        exif = Image.Exif()
        exif[270] = "private"
        Image.new("RGB", (640, 420), (50, 40*i, 90)).save(photo, "JPEG", exif=exif)
        meta = {"name": f"private-{i}{ext}", "id": key, "kind": "image", "extension": ext,
                "size": photo.stat().st_size}
        (directory / "item.json").write_text(json.dumps(meta))
        return key

    def run_job(self, replies):
        async def answer(host, data, request):
            self.assertEqual(list(self.projects.glob("*/project.json")), [])
            self.assertLessEqual(len(data["prompt"]), 16000)
            self.assertIn(navi_plan.SKILL, data["prompt"])
            self.assertNotIn("private", data["prompt"].replace("keep private information", ""))
            with Image.open(BytesIO(b64decode(data["image"]["data"]))) as image:
                self.assertFalse(image.getexif())
                self.assertGreater(image.width, 50)
            self.prompts.append(data["prompt"])
            return json.dumps(replies.pop(0))
        with patch.object(navi, "saved_reply", answer):
            asyncio.run(shoot_jobs.run(self.job, self.library, "test", self.groups, "A summer book", 40))
        self.assertEqual(replies, [])
        self.assertEqual(list((self.projects / ".staging").iterdir()), [])

    def project_with_copies(self):
        project = self.projects / project_edits.create_project(self.projects, "Private project")["id"]
        sources = []
        for key, in self.groups:
            folder = self.library / key
            sources.append((project_edits.read_record(folder / "item.json"), folder / "original.jpg"))
        project_media.add_items(project, sources)
        return project

    def test_new_edition_pins_alternatives_and_reproofs_before_saving(self):
        source = self.project_with_copies()
        self.groups.append([self.source(4)])
        other = self.project_with_copies()
        before = project_media.list_items(source)
        organization.update_locations(self.library, self.groups[0], {"lat": 60.12345, "lng": 5.23456})
        data = dict(projectId=source.name, items=before, language="nb", refine=True,
                    places=True, reference=other.name)
        selection = dict(design([1, 4, 3]), title="Hav og skog", cover=3,
                         edits={"4": {"caption": "Inn mellom trærne.", "adjustments": {"zoom": 17}}})
        selection["spreads"][0].update(layout="details", chapter="Kysten")
        replies = [selection, APPROVE, {"approved": False, "message": "Løft skyggene.",
                   "edits": {"1": {"adjustments": {"shadows": 12}}}}, APPROVE, APPROVE]

        async def reply(chat, data, job):
            self.assertEqual(chat.project, source)
            self.assertEqual(len(list(self.projects.glob("*/project.json"))), 2)
            self.assertNotIn("private-", data["prompt"])
            self.assertNotIn("60.12345", data["prompt"])
            self.assertIn("Bokmål", data["prompt"])
            self.prompts.append(data["prompt"])
            return json.dumps(replies.pop(0))

        async def run():
            await shoot_jobs.endpoint(AsyncMock(method="POST"), self.library)
            await shoot_jobs.active.task
            return shoot_jobs.active

        with (patch.object(shoot_jobs, "active", None), patch.object(navi, "configured_host", return_value="test"),
              patch.object(project_edits, "read_payload", return_value=data), patch.object(navi, "saved_reply", reply)):
            job = asyncio.run(run())
        self.assertEqual(job.state, "ready", job.error)
        self.assertIn('"pin":[60.1,5.2]', self.prompts[0])
        self.assertEqual(job.project["located"], 1)
        self.assertIn("optional alternatives [4]", self.prompts[0])
        self.assertEqual(sum("Independent book critic." in p for p in self.prompts), 2)
        self.assertEqual(project_media.list_items(source), before)
        project = self.projects / job.id
        items = project_media.list_items(project)
        self.assertEqual(items[0]["adjustments"]["shadows"], 12)
        self.assertEqual(items[1]["adjustments"]["zoom"], 17)
        html = album_export.album_preview(project).body.decode()
        for part in ('lang="nb"', '3 bilder', 'Inn mellom trærne.', 'spread-3 details', 'width="640"', 'Neste bilde'):
            self.assertIn(part, html)
        with project_media.snapshot(project) as (snapshot, cover):
            album_export.write_archive(project, job.project["name"], snapshot, cover,
                                       album_export.ExportJob("test", project, "full"))
        with ZipFile(project / "album.zip") as archive:
            self.assertIn(b'lang="nb"', archive.read("index.html"))
            self.assertTrue(archive.read("book.pdf").startswith(b"%PDF"))

    def test_library_edition_uses_native_review_and_respects_small_limit(self):
        self.job.language = "en"
        self.run_job([{"keep": [1, 2, 3]}, design([2, 1]), APPROVE, APPROVE])
        self.assertEqual(self.job.state, "ready", self.job.error)
        self.assertIn("Technical review.", self.prompts[-2])
        self.assertEqual(self.job.project["selected"], 2)

    def test_edition_retries_with_specific_feedback_before_reproof(self):
        self.job.language = "nb"
        valid = design([1, 2])
        self.run_job([{"keep": [1, 2]}, design([1, 1]), {**valid, "cover": 99},
                      {**valid, "spreads": [{"photos": [1, 2], "layout": "details"}]}, valid, APPROVE,
                      {"approved": False, "message": "Endre."}, APPROVE])
        self.assertEqual(self.job.state, "ready", self.job.error)
        self.assertIn("Photo 1 appears twice", self.prompts[2])
        self.assertIn("local numeric cover ID", self.prompts[3])
        self.assertIn("Layout does not match", self.prompts[4])
        self.assertIn("Only reject with concrete", self.prompts[-1])

    def test_rejected_pair_can_only_be_reconsidered_once_across_batches(self):
        primary = [shoot.Frame(n, n, {}, Path(), Path(), metrics={}) for n in range(1, 12)]
        extras = [shoot.Frame(n, 12, {}, Path(), Path(), metrics={}) for n in (12, 13)]
        parts = list(album_critic.candidates(primary, primary + extras))
        self.assertEqual(len(parts), 2)
        self.assertEqual([f.capture for _, choices in parts for f in choices], [12])

    def test_edition_privacy_and_critic_scope(self):
        frames = [pair[0] for pair in shoot_jobs.sources(self.library, self.groups, self.library)]
        with patch.object(album_critic, "camera_context", side_effect=AssertionError):
            self.assertEqual(album_critic.context(self.library, frames, False), {1: {}, 2: {}, 3: {}})
        with patch.object(album_critic, "camera_context", return_value=("2026:01:04", {"lat": 35.112, "lng": -5.26})):
            self.assertEqual(album_critic.context(self.library, frames, True)[1]["cameraGPS"], [35.1, -5.3])
        for bad in ({"drop": [1]}, {"cover": 8}, {"edits": {"4": {}}}, {"approved": True, "drop": [2]}):
            with self.assertRaises(ValueError):
                album_critic.critique({"approved": False, "message": "Reason", **bad},
                                      [{"id": "1"}, {"id": "2"}], {"cover": 1}, shoot.numbered(frames))
        plan = design([1, 2])
        plan["spreads"][0]["layout"] = "details"
        with self.assertRaises(ValueError):
            shoot.design_for(plan, shoot.numbered(frames), 2)

    def test_project_job_starts_from_saved_copies_and_leaves_source_untouched(self):
        project = self.project_with_copies()
        first, second, third = project_media.list_items(project)
        folder = project_media.create_folder(project, {"name": "Trees"})
        settings = project_edits.DEFAULT_ADJUSTMENTS | {"crop": "square", "warmth": 21}
        first = project_media.update_item(project, first["id"], {
            "adjustments": settings, "title": "Pines", "caption": "Soft light " * 80,
            "overlay": {"icon": "flower", "text": "June"}, "style": "artsy", "folderId": folder["id"],
        })
        project_media.set_cover(project, third["id"])
        video = self.library / "clip.mov"
        video.write_bytes(b"skipped")
        project_media.add_items(project, [({"id": "clip", "kind": "video", "size": 7,
                                            "name": video.name, "extension": ".mov"}, video)])
        before = project_media.album_contents(project)
        navi_style.preferences(project, {"direction": "Quiet summer", "notes": "Warm greens", "learning": True})
        for key, in self.groups:
            (self.library / key / "original.jpg").unlink()
        replies = [{"inspect": [[1, 50, 50]]}, {"keep": [1, 2]}, design([2, 1]),
                   {"edits": {"1": {"adjustments": {"contrast": 12}}}}, APPROVE, APPROVE]

        async def answer(host, data, request):
            self.assertEqual(len(list(self.projects.glob("*/project.json"))), 1)
            self.assertNotIn(project.name, data["prompt"])
            self.assertNotIn("private-1.jpg", data["prompt"])
            self.assertIn("Quiet summer", data["prompt"])
            self.assertIn("Warm greens", data["prompt"])
            if "Development." in data["prompt"]:
                self.assertIn("Pines", data["prompt"])
                self.assertIn('"warmth":21', data["prompt"])
            return json.dumps(replies.pop(0))

        async def start():
            response = await shoot_jobs.endpoint(AsyncMock(method="POST"), self.library)
            self.assertEqual(response.status_code, 202)
            self.assertEqual(json.loads(response.body)["sourceProjectId"], project.name)
            await shoot_jobs.active.task
            return shoot_jobs.active

        body = {"projectId": project.name, "items": [first, second, third], "maximum": 2}
        with (patch.object(shoot_jobs, "active", None), patch.object(navi, "saved_reply", answer),
              patch.object(navi, "configured_host", return_value="test"),
              patch.object(project_edits, "read_payload", return_value=body)):
            job = asyncio.run(start())
        self.assertEqual(job.state, "ready", job.error)
        self.assertFalse(replies)
        self.assertEqual(project_media.album_contents(project), before)
        self.assertEqual(job.project["captures"], 3)
        self.assertEqual(job.project["brief"], "Quiet summer")
        result, cover = project_media.album_contents(self.projects / job.id)
        self.assertEqual([i["sourceId"] for i in result], [second["sourceId"], first["sourceId"]])
        self.assertEqual(cover, result[0]["id"])
        self.assertEqual(result[1]["adjustments"], settings | {"contrast": 12, "preset": "custom"})
        for key in ("title", "caption", "overlay", "style"):
            self.assertEqual(result[1][key], first[key])
        self.assertIsNone(result[1]["folderId"])
        self.assertFalse(list((self.projects / ".staging").iterdir()))

    def test_library_album_resumes_saved_turns_then_publishes_once(self):
        thread = "navi-9c558801-3de8-4d44-bd54-02168c18da76"

        async def request(method="GET", **payload):
            req = AsyncMock(method=method, headers={"content-type": "application/json"}, query_params={})
            req.json.return_value = payload
            result = await shoot_jobs.endpoint(req, self.library)
            if method == "POST":
                await shoot_jobs.active.task
            return json.loads(result.body)

        with (patch.object(shoot_jobs, "active", None), patch.object(navi, "exchange") as exchange,
              patch.object(navi, "configured_host", return_value="test")):
            exchange.side_effect = [{"thread": thread}, {"saved": True, "reply": '{"keep":[1,2]}'},
                                    HTTPException(503, "offline")]
            job = asyncio.run(request("POST", groups=self.groups, brief="Summer", maximum=2))
            self.assertEqual(exchange.call_args_list[0].args[1]["project_id"], job["id"])
            self.assertEqual(asyncio.run(request())["saved"], 1)
            shoot_jobs.active = None
            exchange.side_effect = [{"thread": thread}, {"state": "done", "reply": json.dumps(design([2, 1]))},
                                    *({"saved": True, "reply": json.dumps(r)} for r in ({"edits": {}}, APPROVE, APPROVE))]
            asyncio.run(request("POST", resume=job["id"]))
            final = asyncio.run(request())
            self.assertEqual(final["state"], "ready", final["error"])
            self.assertEqual(final["project"]["id"], job["id"])
            self.assertEqual(final["saved"], 5)
            with self.assertRaises(HTTPException):
                asyncio.run(request("POST", resume=job["id"]))
            self.assertEqual(len(list(self.projects.glob("*/project.json"))), 1)

    def test_project_snapshot_uses_saved_render_and_survives_source_removal(self):
        project = self.project_with_copies()
        first = project_media.list_items(project)[0]
        project_media.update_item(project, first["id"], {
            "adjustments": project_edits.DEFAULT_ADJUSTMENTS | {"crop": "square", "saturation": -100},
        })
        expected = project_media.list_items(project)
        with TemporaryDirectory() as folder:
            frame = shoot_jobs.project_sources(project, expected, Path(folder))[0][0]
            project_media.remove_item(project, first["id"])
            shoot_proof.analyze(frame)
            shoot_proof.zoom(frame, 50, 50)
            with Image.open(frame.picture("before")) as preview, Image.open(frame.picture("zoom")) as detail:
                self.assertEqual(preview.size, (420, 420))
                self.assertEqual(len(set(detail.getpixel((100, 100)))), 1)

    def test_stale_or_foreign_project_photos_never_reach_navi(self):
        project = self.project_with_copies()
        photos = project_media.list_items(project)
        project_media.update_item(project, photos[0]["id"], {"title": "New"})
        self.job.sourceProjectId = project.name
        with patch.object(navi, "saved_reply") as answer:
            asyncio.run(shoot_jobs.run(self.job, self.library, "test", photos, "", 40))
            answer.assert_not_awaited()
        self.assertEqual(self.job.state, "failed")
        self.assertIn("changed", self.job.error)
        for body in ({"projectId": "../", "items": photos}, {"projectId": project.name, "groups": self.groups},
                     {"projectId": project.name, "items": []}, {"projectId": True, "items": photos}):
            with (patch.object(project_edits, "read_payload", return_value=body), self.assertRaises(HTTPException)):
                asyncio.run(shoot_jobs.endpoint(AsyncMock(method="POST"), self.library))

    def test_project_pairs_only_matching_versions_in_the_project(self):
        project = self.project_with_copies()
        raw = self.source(4, ".arw")
        folder = self.library / raw
        project_media.add_items(project, [(project_edits.read_record(folder / "item.json"), folder / "original.arw")])
        expected = project_media.list_items(project)
        with TemporaryDirectory() as tmp, patch.object(shoot_jobs, "capture_key", side_effect=["same", "b", "c", "same"]):
            groups = shoot_jobs.project_sources(project, expected, Path(tmp))
            self.assertEqual([len(group) for group in groups], [2, 1, 1])
            self.assertEqual([v.source["id"] for v in groups[0]], [expected[0]["sourceId"], raw])
            self.assertEqual([v.number for group in groups for v in group], [1, 2, 3, 4])
            with self.assertRaises(ValueError):
                shoot.choose([1, 2], shoot.numbered(groups[0]), 2)

    def test_revisions_require_fresh_visual_approval_and_preserve_library(self):
        prefs = {"direction": "", "notes": "Keep skin natural", "learning": True}
        navi_style.preferences(self.projects / "old", prefs)
        originals = {f: f.read_bytes() for f in self.library.glob("*/original*")}
        self.run_job([
            {"inspect": [[1, 40, 30], [2, 20, 50]]}, {"keep": [3, 1, 2]}, design([3], [2, 1]),
            {"edits": {"2": {"title": "Pines", "adjustments": {"exposure": 3, "maskLight": 10}}}},
            {"approved": False, "message": "Lighten less", "edits": {"2": {"adjustments": {"exposure": 1}}}},
            APPROVE, {"approved": False, "message": "Cut repetition", "design": design([2, 1])}, APPROVE,
        ])
        self.assertEqual(self.job.state, "ready", self.job.error)
        self.assertTrue(all("Keep skin natural" in prompt for prompt in self.prompts))
        self.assertEqual(sum("Technical review." in prompt for prompt in self.prompts), 2)
        self.assertEqual(sum("Final album review." in prompt for prompt in self.prompts), 2)
        project = self.projects / self.job.id
        items, cover = project_media.album_contents(project)
        self.assertEqual([item["sourceId"] for item in items], [self.groups[1][0], self.groups[0][0]])
        self.assertEqual(items[0]["id"], cover)
        self.assertEqual(items[0]["adjustments"]["exposure"], 1)
        self.assertEqual(items[0]["title"], "Pines")
        self.assertEqual(items[0]["layout"], "pair")
        self.assertIn("spread-2", album_export.album_preview(project).body.decode())
        self.assertEqual(navi_style.preferences(project)["direction"], "A summer book")
        self.assertEqual(navi_style.preferences(project)["lessons"], [])
        with project_media.snapshot(project) as (snapshot, cover):
            album_export.write_archive(self.library, "Summer", snapshot, cover, album_export.ExportJob("a", project, "full"))
        with ZipFile(self.library / "album.zip") as archive:
            self.assertTrue(archive.read("book.pdf").startswith(b"%PDF"))
            self.assertIn("Pines", archive.read("index.html").decode())
        self.assertTrue(all(f.read_bytes() == original for f, original in originals.items()))

    def test_technical_review_gives_specific_feedback_and_checks_corrected_render(self):
        wrong = {"approved": False, "message": "Lighten", "edits": {"77": {"title": "Not in proof"}}}
        change = {"approved": False, "message": "Lighten", "edits": {"2": {"adjustments": {"exposure": 2}}}}
        self.run_job([{"keep": [2]}, design([2]), {"edits": {}}, wrong, {**change, "approved": True},
                      change, APPROVE, APPROVE])
        self.assertEqual(self.job.state, "ready", self.job.error)
        self.assertIn("printed photo numbers", self.prompts[4])
        self.assertIn("Review only [2]", self.prompts[4])
        self.assertIn("Corrections require approved false", self.prompts[5])
        self.assertIn('"exposure":2', self.prompts[6])
        self.assertIn("Final album review.", self.prompts[7])

    def test_technical_review_isolates_rows_and_requires_every_approval(self):
        thread = "navi-9c558801-3de8-4d44-bd54-02168c18da76"
        path = shoot_jobs.album_journal(self.library, None)
        self.job._journal = shoot_jobs.Journal.start(path, self.job, "test", {"groups": self.groups})
        turns = []

        def run(replies):
            def exchange(host, data):
                if "create" in data:
                    return {"thread": thread}
                self.assertEqual(data["thread"], thread)
                self.assertIn("message_id", data)
                turns.append(data)
                reply = replies.pop(0)
                return {"saved": True, "reply": reply if isinstance(reply, str) else json.dumps(reply)}
            with patch.object(navi, "exchange", exchange):
                asyncio.run(shoot_jobs.run(self.job, self.library, "test", self.groups, "", None))
            self.assertEqual(replies, [])

        invalid = {"approved": False, "message": "Needs a fix"}
        run([{"keep": [1, 2]}, design([1, 2]), {"edits": {}}, "broken", invalid, invalid,
             APPROVE, {"approved": True}, invalid, invalid])
        self.assertEqual(self.job.state, "failed")
        self.assertIn("photo 2", self.job.error)
        self.assertFalse(list(self.projects.glob("*/project.json")))
        self.assertEqual(len(turns), 10)
        self.assertEqual(turns[3]["image"], turns[5]["image"])
        self.assertNotEqual(turns[6]["image"], turns[5]["image"])
        self.assertIn("concrete change", turns[5]["prompt"])
        self.assertIn("visual finding", turns[8]["prompt"])
        self.assertEqual(self.job.saved, 9)
        self.job = shoot_jobs.current_album(self.library, None)
        self.job.resume()
        run([APPROVE, APPROVE])
        self.assertEqual(self.job.state, "ready", self.job.error)
        self.assertEqual(len(turns), 12)
        self.assertEqual(turns[9]["prompt"], turns[10]["prompt"])
        self.assertNotEqual(turns[9]["message_id"], turns[10]["message_id"])
        self.assertIn("Final album review.", turns[-1]["prompt"])

    def test_technical_review_does_not_retry_transport_failures_as_invalid_replies(self):
        director = shoot.Director(self.job, "test", "", 2, {})
        with patch.object(navi, "saved_reply", side_effect=HTTPException(503, "offline")) as send:
            with self.assertRaises(HTTPException) as error:
                asyncio.run(director.ask("Technical review", "", {}, dict, review_numbers=[1, 2]))
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(send.await_count, 1)

    def test_final_grade_changes_repeat_technical_and_book_checks(self):
        self.run_job([{"keep": [1]}, design([1]), {"edits": {}}, APPROVE,
                      {"approved": False, "message": "Too cool", "edits": {"1": {"adjustments": {"temperature": 5}}}},
                      APPROVE, APPROVE])
        self.assertEqual(self.job.state, "ready", self.job.error)
        self.assertEqual(sum("Technical review." in prompt for prompt in self.prompts), 2)
        self.assertEqual(sum("Final album review." in prompt for prompt in self.prompts), 2)

    def test_no_project_after_missing_or_contradictory_review(self):
        self.run_job([{"keep": [1]}, design([1]), {"edits": {}}, APPROVE,
                      {"message": "Nice"}, {"approved": True, "message": "Nice", "design": design([1])}])
        self.assertEqual(self.job.state, "failed")
        self.assertIn("final album review", self.job.error)
        self.assertFalse(list(self.projects.glob("*/project.json")))

    def test_cancellation_prevents_sending(self):
        self.job.cancelled = True
        self.run_job([])
        self.assertEqual(self.job.state, "cancelled")
        self.assertFalse(list(self.projects.glob("*/project.json")))

    def test_large_shoot_batches_and_playoffs_stay_visual(self):
        director = shoot.Director(self.job, "test", "", 40, {})
        groups = [[shoot.Frame(i, i, {}, Path(), Path(), metrics={})] for i in range(1, 1001)]
        sheets = []
        def sheet(batch, mode):
            sheets.append([f.number for f in batch])
            return {"name": "contact.jpg", "data": "data"}
        async def pick(host, data, request):
            self.assertIn("image", data)
            self.assertLess(len(data["prompt"]), 16000)
            limit = int(re.search(r"Keep up to (\d+) distinct", data["prompt"])[1])
            self.assertTrue(0 < limit <= len(sheets[-1]))
            return json.dumps({"keep": sheets[-1][:limit]})
        with patch.object(shoot_proof, "analyze", lambda f: f), patch.object(shoot_proof, "sheet", sheet), \
                patch.object(navi, "saved_reply", pick):
            frames = asyncio.run(director.shortlist(groups))
            # 73 finalists leave a singleton batch, which still deserves a choice.
            director.maximum = 60
            smaller = asyncio.run(director.shortlist(groups[:73]))
            self.assertEqual(len(smaller), 60)
            self.assertIn(73, smaller)
        self.assertEqual([n for batch in sheets[:84] for n in batch], list(range(1, 1001)))
        self.assertEqual(len(frames), 60)

    def test_unlimited_book_reviews_all_sections_before_publication(self):
        director = shoot.Director(self.job, "test", "", 151, {})
        frames = {n: shoot.Frame(n, n, {}, Path(), self.library) for n in range(1, 152)}
        for frame in frames.values():
            Image.new("RGB", (40, 30)).save(frame.picture("after"))
        sections = []
        proofs = []

        async def reply(host, data, request):
            self.assertLess(len(data["prompt"]), 15500)
            if "Art direction." in data["prompt"]:
                numbers = json.loads(re.search(r"Photo numbers: (\[.*?\])", data["prompt"])[1])
                sections.append(numbers)
                proposal = design(*[[n] for n in numbers])
                if len(sections) > 1:
                    proposal.update(title="Drift", palette="ink")
                return json.dumps(proposal)
            self.assertIn("Final album review.", data["prompt"])
            self.assertEqual(data["image"]["name"], "book.jpg")
            proofs.append(data["image"])
            return json.dumps(APPROVE)

        async def develop(available, plan):
            return {n: {"kind": "image"} for row in plan["spreads"] for n in row["photos"]}

        with (patch.object(director, "shortlist", return_value=frames),
              patch.object(director, "develop", develop),
              patch.object(shoot_proof, "sheet", return_value={}),
              patch.object(navi, "saved_reply", reply)):
            book, items, _, review = asyncio.run(director.direct([]))
        self.assertEqual(len(proofs), 3)
        self.assertIn("3 sections", review)
        self.assertEqual(book["title"], "Summer")
        self.assertEqual(book["cover"], 1)
        self.assertEqual({item["palette"] for item in items}, {"sand"})
        self.assertEqual([int(item["id"]) for item in items], list(frames))

    def test_optional_album_limit(self):
        async def start(**options):
            request = AsyncMock(method="POST", headers={"content-type": "application/json"})
            request.json.return_value = dict(groups=self.groups, **options)
            with (patch.object(shoot_jobs, "active", None), patch.object(shoot_jobs, "run"),
                  patch.object(navi, "configured_host", return_value="test")):
                result = await shoot_jobs.endpoint(request, self.library)
                await shoot_jobs.active.task
                self.assertEqual(json.loads(result.body)["maximum"], options.get("maximum"))

        asyncio.run(start())
        for limit in (None, 1, 61, 10000):
            asyncio.run(start(maximum=limit))
        for invalid in (0, -1, 1.5, "151", True):
            with self.assertRaises(HTTPException):
                asyncio.run(start(maximum=invalid))

    def test_pairing_rejects_both_versions_and_unknown_or_duplicate_picks(self):
        self.groups[0].append(self.source(4, ".arw"))
        frames = shoot.numbered([f for group in shoot_jobs.sources(self.library, self.groups, self.library) for f in group])
        for numbers in ([1, 2], [1, 1], [True], [1, 9], []):
            with self.assertRaises(ValueError):
                shoot.choose(numbers, frames, 2)
        self.assertEqual(shoot.choose([2], frames, 1)[0].path.suffix, ".arw")
        for groups in ([[self.groups[1][0]]]*2, [["../"]], [self.groups[0][::-1]]):
            with self.assertRaises(HTTPException):
                shoot_jobs.sources(self.library, groups, self.library)

    def test_bad_edits_never_publish(self):
        self.run_job([{"keep": [1]}, design([1]), {"edits": {"1": {"adjustments": {"temperature": 120}}}},
                      {"edits": {"1": {"path": "../"}}}])
        self.assertEqual(self.job.state, "failed")
        self.assertFalse(list(self.projects.glob("*/project.json")))

    def test_active_job_rejects_concurrent_start_and_wrong_cancel(self):
        with patch.object(shoot_jobs, "active", self.job), patch.object(project_edits, "read_payload", return_value={}):
            for method in ("DELETE", "POST"):
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(shoot_jobs.endpoint(AsyncMock(method=method), self.library))
                self.assertEqual(error.exception.status_code, 409)
            self.assertFalse(self.job.cancelled)

    def test_transparent_pixels_stay_private_and_detail_is_native_scale(self):
        path = self.library / "hidden.png"
        frame = shoot.Frame(1, 1, {"extension": ".png"}, path, self.library)
        with Image.new("RGBA", (800, 600), (255, 0, 0, 0)) as photo:
            # A contrasting mark 100 pixels from center lets us measure the sheet scale.
            photo.paste("white", (498, 295, 503, 306))
            photo.save(path)
            readings = shoot_proof.inspect(photo, frame, "after")
        self.assertLess(readings["tone"][0], 30)
        shoot_proof.analyze(frame)
        shoot_proof.zoom(frame, 50, 50)
        for label in ("before", "after", "before-detail", "after-detail", "zoom"):
            with Image.open(frame.picture(label)) as image:
                self.assertLess(image.getpixel((10, 10))[0], 30)
        for mode, center_x in (("zoom", 1151), ("review", 1278)):
            sheet = shoot_proof.sheet([frame] * 4, mode)
            with Image.open(BytesIO(b64decode(sheet["data"]))) as image:
                self.assertGreater(image.getpixel((center_x + 100, 220))[0], 230)
                self.assertLess(image.getpixel((center_x + 96, 220))[0], 50)

    def test_photo_controls_render_and_stay_in_range(self):
        photo = self.library / self.groups[0][0] / "original.jpg"
        with Image.open(photo) as im:
            original = im.convert("RGB")
        default = project_edits.DEFAULT_ADJUSTMENTS
        for key, (low, high) in develop.RANGES.items():
            for invalid in [low - 1, high + 1, True, "1"]:
                with self.assertRaises(HTTPException):
                    project_edits.read_adjustments({"adjustments": default | {key: invalid}})
        for value in ("maskLight", "exposure", "temperature", "tint", "red", "curveLow", "shadows", "blacks"):
            with project_edits.render(photo, default | {value: 20}) as changed:
                self.assertTrue(ImageChops.difference(original, changed).getbbox(), value)
        adjustment = default | {"crop": "square", "zoom": 20, "focusX": 80, "maskLight": 60, "distortion": 8,
                                "straighten": 20, "denoise": 12, "sharpen": 10}
        with project_edits.render(photo, adjustment) as changed:
            self.assertEqual(changed.size, (378, 378))
            self.assertGreater(changed.getpixel((189, 189))[0], changed.getpixel((0, 0))[0])
        video = {"kind": "video", "adjustments": default}
        with self.assertRaises(HTTPException):
            navi_plan.suggested_edit(video, {"adjustments": {"highlights": -10}})

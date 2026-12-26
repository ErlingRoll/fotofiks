import asyncio
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from PIL import Image
from starlette.exceptions import HTTPException

from backend import navi, navi_plan, project_edits, project_media, trip_captions, trip_history as trip


T = "2025-12-12T03:00:00Z"
NOW = trip.timestamp(T)


class MatchTests(unittest.TestCase):
    def test_exports_and_combined_tracks(self):
        formats = [
            {"locations": [{"timestampMs": str(int(NOW * 1000)), "latitudeE7": 512345678, "longitudeE7": -1023456}]},
            {"semanticSegments": [{"timelinePath": [{"point": "51.2345678°, -0.1023456°", "time": T}]}]},
            [{"startTime": T, "timelinePath": [{"point": "geo:51.2345678,-0.1023456",
                                                 "durationMinutesOffsetFromStartTime": "0"}]}],
            {"rawSignals": [{"position": {"timestamp": T, "latLng": "51.2345678°, -0.1023456°"}}]},
            {"data": [{"tst": NOW, "lat": 51.2345678, "lon": -0.1023456, "acc": 25}]},
        ]
        fixtures = [json.dumps(f) for f in formats] + [
            T + '\t*\t{"_type":"location","lat":51.2345678,"lon":-0.1023456,"tst":' + str(NOW) + '}',
            f'timestamp,latitude,longitude\n{T},51.2345678,-0.1023456',
            f'<gpx xmlns="g"><trk><trkpt lat="51.2345678" lon="-0.1023456"><time>{T}</time></trkpt></trk></gpx>',
        ]
        points = []
        for n, fixture in enumerate(fixtures, 1):
            point, = trip.parse(fixture, n)
            self.assertEqual(trip.History([point]).match(NOW), {"seconds": 0, "source": n, "area": [51.23, -0.1]})
            points.append(point)
        self.assertEqual(trip.History(points).match(NOW + 10)["seconds"], 10)

    def test_visit_and_bad_input(self):
        visit = {"startTime": T, "endTime": "2025-12-12T04:00:00Z",
                 "visit": {"topCandidate": {"placeLocation": {"latLng": "51.1°, -0.5°"}}}}
        history = trip.History(trip.parse(json.dumps([visit]), 1))
        self.assertIsNone(history.match(NOW - 1))
        self.assertIsNone(history.match(NOW + 3600))
        self.assertIsNone(history.match(NOW + 600)["seconds"])
        for data in ["", "{}", "<!DOCTYPE gpx><gpx/>", "a,b,c", "timestamp,lat,lon\n2025-01-01T00:00,30,40",
                     '{"lat":35,"lon":10,"acc":180,"tst":1734150000}', '{"lat":91,"lon":10,"tst":1734150000}']:
            with self.assertRaises(HTTPException):
                trip.parse(data, 1)

    def test_movement_and_cutoff(self):
        a = trip.Fix(NOW, 51, 1, 20, 1)
        b = trip.Fix(NOW + 60, 52, 1, 10, 2)
        self.assertEqual(trip.History([b, a]).match(NOW + 30), {"conflict": True})
        self.assertEqual(trip.History([a]).match(NOW + 120)["seconds"], 120)
        self.assertIsNone(trip.History([a]).match(NOW + 121))

    def test_clocks(self):
        raw = datetime(2025, 12, 12, 12)
        self.assertEqual(trip.instant(raw, "Asia/Tokyo", 0), NOW)
        self.assertEqual(trip.instant(raw, "Europe/Oslo", 50), NOW + 8 * 3600 + 50)
        self.assertEqual(trip.instant(datetime.fromisoformat("2025-12-12T12:01:00+09:00"), "UTC", -60), NOW)
        self.assertIsNone(trip.instant(raw, "", 0))
        for month, day in [(3, 30), (10, 26)]:
            self.assertIsNone(trip.instant(datetime(2025, month, day, 2, 30), "Europe/Oslo", 0))


class TripTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.project = root / project_edits.create_project(root, "Lake")["id"]
        path = root / "test.jpg"
        exif = Image.Exif()
        exif[34665] = {36867: "2025:12:12 12:00:00", 36881: "+09:00"}
        Image.new("RGB", (300, 200), "#adfeaf").save(path, exif=exif)
        item = dict(name="test.jpg", extension=".jpg", size=path.stat().st_size, id="a", kind="image")
        first, = project_media.add_items(self.project, [(item, path)])["items"]
        self.key = first["id"]
        project_media.set_cover(self.project, self.key)
        project_media.update_item(self.project, self.key, {"caption": "Vann"})
        self.items, self.cover = project_media.album_contents(self.project)
        self.revision = project_media.revision(self.items, self.cover)

    def call(self, **kwargs):
        request = AsyncMock()
        request.is_disconnected.return_value = False
        with patch.object(project_edits, "read_payload", return_value=kwargs):
            response = asyncio.run(trip_captions.endpoint(self.project, request))
        return json.loads(response.body)

    def test_match_and_caption_review_no_history_in_chat(self):
        gps = json.dumps(dict(tst=NOW, lat=51.234567, lon=-0.102456, tid="do not share"))
        with patch.object(navi, "saved_reply", side_effect=AssertionError):
            data = self.call(action="match", files=[gps], items=self.items, coverItemId=self.cover)
            self.assertEqual(data["photos"][0]["match"]["seconds"], 0)
            self.assertTrue(data["photos"][0]["hasZone"])
        replies = AsyncMock(side_effect=['{"order":["1"]}', '{"labels":{"1":"Innsjø"}}'])
        with patch.object(navi, "configured_host", return_value="test"), patch.object(navi, "saved_reply", replies):
            labels = self.call(action="suggest", photos={self.key: [51.234567, -0.102456]},
                               revision=self.revision, visualOnly=False)
        self.assertEqual(labels, {self.key: "Innsjø"})
        chat, data, _ = replies.call_args.args
        self.assertEqual(chat.project, self.project)
        self.assertNotIn("51.234567", data["prompt"])
        self.assertIn("51.23", data["prompt"])
        self.assertNotIn("do not share", data["prompt"])
        self.assertIn("image", data)
        self.assertEqual(project_media.album_contents(self.project), (self.items, self.cover))
        plan = dict(revision=self.revision, changes={self.key: {"caption": labels[self.key]}},
                    order=[self.key], coverItemId=self.cover)
        saved = navi_plan.apply_plan(self.project, plan)
        self.assertEqual(saved["items"], [dict(self.items[0], caption="Innsjø")])
        navi_plan.apply_plan(self.project, saved["undo"])
        self.assertEqual(project_media.album_contents(self.project), (self.items, self.cover))

    def test_cover_alone_changed_before_matching(self):
        project_media.set_cover(self.project, None)
        with self.assertRaises(HTTPException) as stale:
            self.call(action="match", items=self.items, coverItemId=self.cover)
        self.assertEqual(stale.exception.status_code, 409)
        self.assertEqual(project_media.album_contents(self.project), (self.items, None))

    def test_reject_invalid_labels_and_stale_photos(self):
        for bad in [{"order": []}, {"labels": {"2": "Hytte"}}, {"labels": {"1": "Et bilde av oss."}},
                    {"labels": {"1": "35.235,40.5"}}, {"labels": {"1": {"caption": "x"}}}]:
            with self.assertRaises(ValueError):
                trip_captions.labels(json.dumps(bad), self.items)
        with self.assertRaises(HTTPException):
            self.call(action="suggest", revision="stale", photos={self.key: None}, visualOnly=True)
        with self.assertRaises(HTTPException):
            self.call(action="match", items=[])

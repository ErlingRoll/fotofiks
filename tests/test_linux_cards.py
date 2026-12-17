import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from starlette.exceptions import HTTPException

from backend import app, linux_cards, sd_cards


@unittest.skipUnless(sys.platform == "linux", "Requires Linux filesystem semantics")
class LinuxCardsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.root = base / "Camera roll"
        self.root.mkdir()
        self.mounts = base / "mountinfo"
        self.enterContext(patch.object(linux_cards, "MOUNTINFO", self.mounts))
        self.enterContext(patch.object(app, "LIBRARY", base / "library"))
        self.enterContext(patch.object(sd_cards, "SUPPORTED", True))
        self.enterContext(patch.object(linux_cards, "time", SimpleNamespace(monotonic=lambda: 0)))
        self.run_lsblk = self.enterContext(patch.object(linux_cards.subprocess, "run"))
        self.addCleanup(linux_cards._devices.cache_clear)
        self.mount()
        self.devices()

    def mount(self, mount_id=10, target=None, tree="/", fs="exfat"):
        dev = self.root.stat().st_dev
        self.number = f"{os.major(dev)}:{os.minor(dev)}"
        path = str(target or self.root).replace("\\", r"\134").replace(" ", r"\040")
        self.mounts.write_text(f"{mount_id} 1 {self.number} {tree} {path} rw shared:3 - {fs} /dev/sdb1 rw\n")

    def devices(self, disk="sdb", partition="sdb1", removable=True, bus="usb", uuid="AA01-0203", label="SONY"):
        rows = [
            {"name": disk, "pkname": None, "type": "disk", "rm": removable, "tran": bus,
             "maj:min": "8:16", "uuid": None, "label": None},
            {"name": partition, "pkname": disk, "type": "part", "rm": False, "tran": None,
             "maj:min": self.number, "uuid": uuid, "label": label},
        ]
        self.run_lsblk.return_value.stdout = json.dumps({"blockdevices": rows}).encode()

    def test_poll_then_replug_at_another_path_and_swap_card(self):
        first, = sd_cards.connected_cards()
        self.assertEqual(first.display(), {"id": first.id, "label": "SONY", "drive": "/dev/sdb1"})
        self.assertEqual(sd_cards.connected_cards(), [first])
        self.run_lsblk.assert_called_once()
        request = SimpleNamespace(path_params={"card_id": first.id})
        self.mounts.write_text("")
        with self.assertRaises(HTTPException) as missing:
            app.selected_card(request)
        self.assertEqual(missing.exception.status_code, 410)
        self.root = self.root.rename(self.root.with_name("New name"))
        self.mount(11)
        self.devices("sdc", "sdc1")
        self.assertEqual(app.selected_card(request).root, self.root)
        self.mount(12)
        self.devices("sdc", "sdc1", uuid="1234-FFFF")
        self.assertNotEqual(sd_cards.connected_cards()[0].id, first.id)

    def test_fixed_usb_and_native_readers_require_camera_folders(self):
        self.devices(removable="0")
        self.assertEqual(sd_cards.connected_cards(), [])
        (self.root / "PRIVATE/M4ROOT/CLIP").mkdir(parents=True)
        self.assertEqual(len(sd_cards.connected_cards()), 1)
        self.mount(11, fs="vfat")
        self.devices("mmcblk0", "mmcblk0p1", False, None)
        self.assertEqual(sd_cards.connected_cards()[0].device, "/dev/mmcblk0p1")
        self.mount(12, fs="ext4")
        self.assertEqual(sd_cards.connected_cards(), [])
        self.mount(13)
        self.devices(removable=False, bus="sata")
        self.assertEqual(sd_cards.connected_cards(), [])

    def test_unavailable_and_unsafe_mounts_are_ignored(self):
        for target, tree in [("/", "/"), (self.root, "/subdir"), (self.root / "gone", "/")]:
            self.mount(target=target, tree=tree)
            self.assertEqual(sd_cards.connected_cards(), [])
        self.mount()
        self.mounts.write_text(self.mounts.read_text() * 2)
        self.assertEqual(len(sd_cards.connected_cards()), 1)
        self.mounts.write_text(self.mounts.read_text().replace(self.number, "8:99"))
        self.assertEqual(sd_cards.connected_cards(), [])

    def test_uuid_missing_or_shared(self):
        self.devices(uuid=None, label=None)
        card, = sd_cards.connected_cards()
        self.assertEqual(card.label, self.root.name)
        self.assertEqual(sd_cards.connected_cards(), [card])
        self.mounts.write_text("")
        self.assertEqual(sd_cards.connected_cards(), [])
        self.mount(10)
        self.assertNotEqual(sd_cards.connected_cards()[0].id, card.id)
        card, = sd_cards.connected_cards()
        self.mount(12)
        self.assertNotEqual(sd_cards.connected_cards()[0].id, card.id)
        request = SimpleNamespace(path_params={"card_id": card.id})
        with patch.object(sd_cards, "connected_cards", return_value=[card, card]):
            with self.assertRaises(HTTPException) as ambiguous:
                app.selected_card(request)
            self.assertEqual(ambiguous.exception.status_code, 409)

    def test_scan_import_and_repeat(self):
        photo = self.root / "DCIM/100MSDCF/Fjord.jpg"
        photo.parent.mkdir(parents=True)
        Image.new("RGB", (12, 8), "blue").save(photo)
        video = self.root / "PRIVATE/M4ROOT/CLIP/C0001.MP4"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"test")
        (photo.parent / "linked.jpg").symlink_to(photo)
        (self.root / "DCIM/link").symlink_to(self.root)
        card, = sd_cards.connected_cards()
        request = SimpleNamespace(path_params={"card_id": card.id}, headers={"content-type": "application/octet-stream"})
        files = json.loads(app.list_sd_media(request).body)
        self.assertEqual([entry["name"] for entry in files], ["Fjord.jpg", "C0001.MP4"])
        request.query_params = {"path": files[0]["path"]}
        self.assertEqual(app.import_sd_media(request).status_code, 201)
        self.assertTrue(json.loads(app.import_sd_media(request).body)["duplicate"])
        self.assertTrue(photo.exists())
        for relative in ["DCIM/../Fjord.jpg", "DCIM/100MSDCF/linked.jpg", "/etc/passwd"]:
            with self.assertRaises((ValueError, OSError)):
                sd_cards.media_file(card, relative)

    def test_failed_probe_can_recover(self):
        self.run_lsblk.side_effect = subprocess.TimeoutExpired("lsblk", 3)
        with self.assertRaises(HTTPException) as error:
            app.list_sd_cards(None)
        self.assertEqual(error.exception.status_code, 503)
        self.run_lsblk.side_effect = None
        response = json.loads(app.list_sd_cards(None).body)
        self.assertTrue(response["supported"])
        self.assertEqual(len(response["cards"]), 1)

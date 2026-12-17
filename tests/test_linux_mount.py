import json
import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from starlette.exceptions import HTTPException

from backend import app, linux_cards, linux_mount as mount, sd_cards


def properties(**values):
    return {key: {"data": value} for key, value in values.items()}


class LinuxMountTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(mount, "_attempts", {}))
        self.run = self.enterContext(patch.object(mount.subprocess, "run"))
        self.device = dict(name="sdb1", pkname="sdb", uuid="0123-4567", fstype="exfat", label="Camera",
                           simple=True, removable=True, bus="usb")
        self.devices = {"8:17": self.device}
        self.block = properties(IdUsage="filesystem", IdType="exfat", IdUUID="0123-4567", HintIgnore=False,
                                HintSystem=False, HintAuto=True, Configuration=[], Drive="/drive")
        self.fs = properties(MountPoints=[])
        self.drive = properties(MediaAvailable=True, Media="flash_sd")
        self.path = mount.ROOT + "/block_devices/sdb1"
        self.objects = {
            self.path: {mount.SERVICE + ".Block": self.block, mount.SERVICE + ".Filesystem": self.fs},
            "/drive": {mount.SERVICE + ".Drive": self.drive},
        }
        self.run.side_effect = self.reply

    def reply(self, command, **kwargs):
        data = self.objects if "GetManagedObjects" in command else "/run/media/test/Camera"
        return SimpleNamespace(stdout=json.dumps({"data": [data]}))

    def scan(self, selected="auto"):
        return mount.prepare(self.devices, set(), selected)

    def test_mount_once_read_only_and_again_after_removal(self):
        self.scan()
        self.scan()
        self.assertEqual(self.run.call_count, 2)
        args, kwargs = self.run.call_args
        self.assertEqual(args[0], [
            "busctl", "--system", "--json=short", "--allow-interactive-authorization=no", "--timeout=5s",
            "call", mount.SERVICE, self.path, mount.SERVICE + ".Filesystem", "Mount", "a{sv}", "2",
            "auth.no_user_interaction", "b", "true", "options", "s", "ro,nosuid,nodev,noexec",
        ])
        self.assertLessEqual(kwargs["timeout"], 6)
        mount.prepare({}, set(), "auto")
        self.scan()
        self.assertEqual(self.run.call_count, 4)

    def test_unformatted_parent_and_reinsertion_while_browser_is_closed(self):
        self.devices["8:16"] = dict(name="sdb", simple=False)
        with patch.object(mount, "_disk_sequence", side_effect=["123", "123", "124"]):
            self.scan()
            self.scan()
            self.scan()
        self.assertEqual(self.run.call_count, 4)

    def test_generic_reader_requires_a_saved_or_explicit_selection(self):
        self.drive.update(properties(Media=""))
        choice, = self.scan()["mountChoices"]
        self.assertEqual(choice["id"], linux_cards.volume_id("0123-4567"))
        self.scan(linux_cards.volume_id("different"))
        self.assertEqual(self.run.call_count, 2)
        self.scan(choice["id"])
        self.assertEqual(self.run.call_count, 4)
        self.assertIn("Mount", self.run.call_args.args[0])

    def test_existing_mount_and_manual_eject_are_respected(self):
        mount.prepare(self.devices, {"8:17"}, "auto")
        self.scan()
        self.run.assert_not_called()
        mount.prepare({}, set(), "auto")
        self.fs.update(properties(MountPoints=[[47, 0]]))
        self.scan()
        self.fs.update(properties(MountPoints=[]))
        self.scan()
        self.assertEqual(self.run.call_count, 1)

    def test_skip_non_camera_filesystems_duplicate_volumes_and_unsafe_names(self):
        for change in [dict(fstype="ext4"), dict(simple=False), dict(name="../sda"), dict(mountpoint="/")]:
            with self.subTest(change):
                mount.prepare({"8:17": {**self.device, **change}}, set(), "auto")
        self.devices["8:33"] = {**self.device, "name": "sdc1"}
        self.assertTrue(self.scan()["mountWarning"])
        self.run.assert_not_called()

    def test_udisks_policy_and_volume_identity_are_rechecked(self):
        original = self.block.copy()
        for change in [dict(HintSystem=True), dict(HintIgnore=True), dict(HintAuto=False),
                       dict(Configuration=[["fstab", {}]]), dict(IdUUID="swapped"), dict(IdType="ext4")]:
            self.block.update(original)
            self.block.update(properties(**change))
            self.scan()
            self.assertIn("GetManagedObjects", self.run.call_args.args[0])
        self.assertEqual(self.run.call_count, 6)

    def test_denied_mount_is_not_repeated_and_absent_service_does_not_break_detection(self):
        self.run.side_effect = FileNotFoundError()
        self.assertIn("file manager", self.scan()["mountWarning"])
        self.run.side_effect = [self.reply(["GetManagedObjects"]), subprocess.CalledProcessError(1, "busctl")]
        self.assertEqual(self.scan()["mountWarning"], mount.MANUAL)
        self.assertEqual(self.scan()["mountWarning"], mount.MANUAL)
        self.assertEqual(self.run.call_count, 3)

    def test_only_app_post_can_request_mounting(self):
        with (
            patch.object(sd_cards, "prepare_cards", return_value={}) as prepare,
            patch.object(sd_cards, "connected_cards", return_value=[]),
        ):
            app.list_sd_cards(SimpleNamespace(method="GET"))
            for headers in [{}, {"x-fotofix-card": "/dev/sda"}]:
                with self.assertRaises(HTTPException) as error:
                    app.list_sd_cards(SimpleNamespace(method="POST", headers=headers))
                self.assertEqual(error.exception.status_code, 400)
            prepare.assert_not_called()
            app.list_sd_cards(SimpleNamespace(method="POST", headers={"x-fotofix-card": "auto"}))
            prepare.assert_called_once_with("auto")

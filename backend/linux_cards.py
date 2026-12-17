"""Find camera volumes visible to the Linux backend without mounting or writing to them."""

import hashlib
import json
import os
import re
import stat
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from threading import Lock
from uuid import uuid4

from .sd_cards import CAMERA_FOLDERS, SdCard, is_camera_directory


MOUNTINFO = Path("/proc/self/mountinfo")
_scan_lock = Lock()
_anonymous_mounts: dict[tuple[str, str, str], str] = {}


@lru_cache(maxsize=1)
def _devices(mounts: str, interval: int) -> dict[str, dict]:
    # A batch rechecks the card for every file. Reuse metadata briefly, but a
    # mount ID change must invalidate it immediately, even at the same path.
    result = subprocess.run(
        ["lsblk", "--json", "--list", "--output", "NAME,PKNAME,TYPE,RM,TRAN,UUID,LABEL,MAJ:MIN"],
        check=True, timeout=3, capture_output=True,
    )
    rows = json.loads(result.stdout)["blockdevices"]
    by_name = {row["name"]: row for row in rows}
    devices = {}
    for row in rows:
        if row["type"] not in ("disk", "part"):
            continue
        disk = by_name.get(row["pkname"]) if row["type"] == "part" else row
        if not disk or disk["type"] != "disk":
            continue
        removable = disk["rm"] in (True, "1")
        # Some USB readers and native SD slots report a fixed disk.
        reader = disk["tran"] == "usb" or disk["name"].startswith("mmcblk")
        if removable or reader:
            devices[row["maj:min"]] = {**row, "removable": removable}
    return devices


def _mount_path(value: str) -> Path:
    # mountinfo uses octal escapes for spaces, tabs, newlines and backslashes.
    return Path(re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), value))


def mounted_cards() -> list[SdCard]:
    # Polls and import requests can overlap. Only retain anonymous tokens for
    # mounts seen on consecutive scans: Linux can reuse a released mount ID.
    with _scan_lock:
        active: dict[tuple[str, str, str], str] = {}
        try:
            return _scan(active)
        finally:
            _anonymous_mounts.clear()
            _anonymous_mounts.update(active)


def _scan(active: dict[tuple[str, str, str], str]) -> list[SdCard]:
    mounts = MOUNTINFO.read_text(encoding="utf-8", errors="surrogateescape")
    devices = _devices(mounts, int(time.monotonic() // 2))
    cards = {}
    for line in mounts.split("\n"):
        fields = line.split(" ", 5)
        if len(fields) != 6:
            continue
        mount_id, _, number, tree, target, options = fields
        device = devices.get(number)
        if not device or tree != "/" or target == "/" or number in cards:
            continue
        if not device["removable"] and not options.partition(" - ")[2].startswith(("vfat ", "exfat ", "msdos ")):
            continue
        root = _mount_path(target)
        try:
            # Ignore stale or overmounted paths and inaccessible volumes.
            info = root.lstat()
            if not stat.S_ISDIR(info.st_mode) or f"{os.major(info.st_dev)}:{os.minor(info.st_dev)}" != number:
                continue
            if not os.access(root, os.R_OK | os.X_OK):
                continue
            if not device["removable"] and not any(is_camera_directory(root, folder) for folder in CAMERA_FOLDERS):
                continue
        except OSError:
            continue

        # Never identify a card by a reusable /dev/sdX name or mount path.
        if device["uuid"]:
            identity = f'uuid:{device["uuid"].casefold()}'
        else:
            key = (mount_id, number, target)
            identity = _anonymous_mounts.get(key) or uuid4().hex
            active[key] = identity
        card_id = "linux-" + hashlib.sha256(identity.encode()).hexdigest()
        label = device["label"] or root.name.encode(errors="replace").decode()
        cards[number] = SdCard(card_id, label, root, f'/dev/{device["name"]}')
    return list(cards.values())

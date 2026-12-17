"""Mount eligible camera cards through the desktop's UDisks2 policy."""

import json
import re
import subprocess
from collections import Counter
from pathlib import Path

from .linux_cards import volume_id


SERVICE = "org.freedesktop.UDisks2"
ROOT = "/org/freedesktop/UDisks2"
SD_MEDIA = {"flash_sd", "flash_sdhc", "flash_sdxc", "flash_sd_combo"}
MANUAL = "Couldn’t mount the card. Open it in your file manager, then try importing again."
# Protected by linux_cards._scan_lock, shared by all browser tabs.
_attempts: dict[tuple[str, str, str], tuple[str, str]] = {}


def _call(path: str, interface: str, method: str, *args: str):
    result = subprocess.run(
        ["busctl", "--system", "--json=short", "--allow-interactive-authorization=no",
         "--timeout=5s", "call", SERVICE, path, interface, method, *args],
        check=True, timeout=6, capture_output=True,
    )
    return json.loads(result.stdout)["data"][0]


def _properties(objects: dict, path: str, interface: str) -> dict:
    values = objects.get(path, {}).get(f"{SERVICE}.{interface}", {})
    return {key: variant["data"] for key, variant in values.items()}


def _sd_reader(drive: dict, disk: str) -> bool:
    if drive.get("Media") in SD_MEDIA:
        return True
    if not drive.get("Media") and SD_MEDIA.intersection(drive.get("MediaCompatibility", [])):
        return True
    if disk.startswith("mmcblk"):
        try:
            return (Path("/sys/class/block") / disk / "device/type").read_text().strip() == "SD"
        except OSError:
            pass
    return False


def _disk_sequence(disk: str) -> str:
    # A reinserted card can have the same device name and UUID, even when
    # no browser tab was polling during the removal.
    try:
        return (Path("/sys/class/block") / disk / "diskseq").read_text().strip()
    except OSError:
        return ""


def prepare(devices: dict, mounted: set[str], selected: str) -> dict:
    """Attempt once per observed insertion. Never undo a user's manual unmount."""
    active = {
        (number, row["name"], row.get("uuid") or ""): row for number, row in devices.items()
        if row["simple"] and row.get("fstype") in ("vfat", "exfat", "msdos")
    }
    for key in _attempts.keys() - active.keys():
        del _attempts[key]
    counts = Counter(row["uuid"].casefold() for row in devices.values() if row.get("uuid"))
    objects = None
    choices = []
    warning = ""
    for key, row in active.items():
        number, name, uuid = key
        if not re.fullmatch(r"sd[a-z]+[0-9]*|mmcblk[0-9]+(?:p[0-9]+)?", name):
            continue
        disk = row["pkname"] or name
        sequence = _disk_sequence(disk)
        if number in mounted or row.get("mountpoint"):
            _attempts[key] = (sequence, "")
            continue
        if key in _attempts:
            previous, issue = _attempts[key]
            if not previous or not sequence or previous == sequence:
                warning = warning or issue
                continue
        if uuid and counts[uuid.casefold()] != 1:
            warning = "Multiple drives share a volume ID. Disconnect the other drive first."
            continue
        card_id = volume_id(uuid) if uuid else None
        try:
            if objects is None:
                objects = _call(ROOT, "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
            path = f"{ROOT}/block_devices/{name}"
            block = _properties(objects, path, "Block")
            fs = _properties(objects, path, "Filesystem")
            if not block or not fs:
                continue  # UDisks may still be probing the new device.
            if fs.get("MountPoints") != []:
                _attempts[key] = (sequence, "")
                continue
            if (block.get("IdUsage") != "filesystem" or block.get("IdType") != row["fstype"]
                    or block.get("IdUUID", "").casefold() != uuid.casefold()
                    or block.get("HintSystem", True) or block.get("HintIgnore", True)
                    or not block.get("HintAuto") or block.get("Configuration")):
                continue
            drive = _properties(objects, block.get("Drive", ""), "Drive")
            if not drive.get("MediaAvailable"):
                continue
            if not _sd_reader(drive, disk):
                # Generic USB readers can look like flash drives. Require the
                # browser's saved selection or an explicit first choice.
                if row["bus"] != "usb" or not uuid or not row["removable"]:
                    continue
                if selected != card_id:
                    choices.append({"id": card_id, "label": row["label"] or "USB volume", "drive": f"/dev/{name}"})
                    continue
            _attempts[key] = (sequence, MANUAL)
            _call(path, f"{SERVICE}.Filesystem", "Mount", "a{sv}", "2",
                  "auth.no_user_interaction", "b", "true", "options", "s", "ro,nosuid,nodev,noexec")
            _attempts[key] = (sequence, "")
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError):
            if objects is None:
                warning = "Automatic mounting needs UDisks2 and busctl. Open the card in your file manager."
                break
            warning = MANUAL
    return {"mountChoices": choices, "mountWarning": warning}

import ctypes
import ntpath
import os
import shutil
import stat
import subprocess
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from string import ascii_uppercase


SUPPORTED = os.name == "nt" or (sys.platform == "linux" and shutil.which("lsblk") is not None)
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
SEM_FAILCRITICALERRORS = 1
CAMERA_FOLDERS = (("DCIM",), ("PRIVATE", "M4ROOT", "CLIP"), ("MP_ROOT",))


class DetectionError(Exception):
    pass


@dataclass(frozen=True)
class SdCard:
    id: str
    label: str
    root: Path
    device: str = ""

    def display(self) -> dict:
        return {"id": self.id, "label": self.label, "drive": self.device or self.root.drive}


def prepare_cards(selected: str) -> dict:
    if not SUPPORTED or sys.platform != "linux":
        return {}
    from .linux_cards import prepare_cards as prepare

    try:
        return prepare(selected)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise DetectionError("Could not read Linux storage devices.") from error


def connected_cards() -> list[SdCard]:
    if not SUPPORTED:
        return []
    if sys.platform == "linux":
        from .linux_cards import mounted_cards

        try:
            return mounted_cards()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            raise DetectionError("Could not read Linux storage devices.") from error

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetLogicalDrives.restype = wintypes.DWORD
    kernel.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    kernel.GetDriveTypeW.restype = wintypes.UINT
    kernel.GetVolumeInformationW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD,
    ]
    kernel.GetVolumeInformationW.restype = wintypes.BOOL
    kernel.SetThreadErrorMode.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel.SetThreadErrorMode.restype = wintypes.BOOL

    drive_mask = kernel.GetLogicalDrives()
    if not drive_mask:
        raise ctypes.WinError(ctypes.get_last_error())

    cards = []
    old_mode = wintypes.DWORD()
    # Empty readers can otherwise display a system dialog when queried.
    changed_mode = kernel.SetThreadErrorMode(SEM_FAILCRITICALERRORS, ctypes.byref(old_mode))
    try:
        for index, letter in enumerate(ascii_uppercase):
            if not drive_mask & (1 << index):
                continue
            mount = f"{letter}:\\"
            drive_type = kernel.GetDriveTypeW(mount)
            if drive_type not in (DRIVE_REMOVABLE, DRIVE_FIXED):
                continue

            label = ctypes.create_unicode_buffer(261)
            filesystem = ctypes.create_unicode_buffer(32)
            serial = wintypes.DWORD()
            if not kernel.GetVolumeInformationW(
                mount, label, len(label), ctypes.byref(serial), None, None, filesystem, len(filesystem),
            ):
                continue

            root = Path(mount)
            format_name = filesystem.value.upper()
            if drive_type == DRIVE_FIXED:
                # Some readers expose the card as a fixed disk.
                if format_name not in {"FAT", "FAT32", "EXFAT"} or not any(
                    is_camera_directory(root, folder) for folder in CAMERA_FOLDERS
                ):
                    continue

            cards.append(SdCard(f"{format_name.lower()}-{serial.value:08x}", label.value or "SD card", root))
    finally:
        if changed_mode:
            kernel.SetThreadErrorMode(old_mode, None)
    return cards


def checked_path(root: Path, parts: tuple[str, ...]) -> tuple[Path, os.stat_result]:
    path = root
    device = root.stat().st_dev if sys.platform == "linux" else None
    for part in parts:
        path /= part
        info = path.lstat()
        if device is not None and info.st_dev != device:
            raise OSError("Camera folders cannot cross filesystems.")
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("Camera folders cannot contain links to other locations.")
    return path, info


def is_camera_directory(root: Path, parts: tuple[str, ...]) -> bool:
    try:
        _, info = checked_path(root, parts)
        return stat.S_ISDIR(info.st_mode)
    except OSError:
        return False


def card_media(card: SdCard, extensions: set[str]) -> list[dict]:
    files = []
    for folder in CAMERA_FOLDERS:
        if not is_camera_directory(card.root, folder):
            continue
        for directory, subfolders, filenames in os.walk(card.root.joinpath(*folder)):
            parent = Path(directory).relative_to(card.root)
            subfolders[:] = [
                name for name in subfolders if is_camera_directory(card.root, (*parent.parts, name))
            ]
            for name in filenames:
                relative = parent / name
                if relative.suffix.lower() not in extensions:
                    continue
                try:
                    _, info = media_entry(card, relative.as_posix())
                except (OSError, ValueError):
                    continue
                files.append({"name": name, "path": relative.as_posix(), "size": info.st_size})
    return sorted(files, key=lambda file: file["path"].casefold())


def media_file(card: SdCard, relative: str) -> Path:
    return media_entry(card, relative)[0]


def media_entry(card: SdCard, relative: str) -> tuple[Path, os.stat_result]:
    parts = tuple(relative.split("/"))
    if any(
        not part or part.endswith((".", " ")) or any(char in part for char in '\\:<>"|?*\0')
        or (ntpath.isreserved(part) if hasattr(ntpath, "isreserved") else PureWindowsPath(part).is_reserved())
        for part in parts
    ):
        raise ValueError("Invalid card file path.")

    uppercase = tuple(part.upper() for part in parts)
    if not any(len(parts) > len(folder) and uppercase[:len(folder)] == folder for folder in CAMERA_FOLDERS):
        raise ValueError("Choose a file in a camera media folder.")

    path, info = checked_path(card.root, parts)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Choose a file on the SD card.")
    return path, info

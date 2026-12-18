"""桌面底部悬浮窗（dock）的数据层：配置读写、U 盘探测、目录预览。"""
from __future__ import annotations

import json
import os
import string
import subprocess
import sys
from pathlib import Path

from .config import config_dir

DOCK_FILE = "dock.json"

DEFAULT_CFG = {"buttons": []}

# 配置窗口里可选的图标名（FluentIcon 枚举名）
ICON_CHOICES = [
    "FOLDER", "DOCUMENT", "DOWNLOAD", "MUSIC", "MOVIE", "PHOTO", "LIBRARY",
    "GLOBE", "LINK", "SETTING", "APPLICATION", "GAME", "EDUCATION",
    "CALENDAR", "PEOPLE", "CLOUD", "HISTORY", "QUICK_NOTE", "SHOPPING_CART",
    "MUSIC_FOLDER", "HELP", "INFO", "SEARCH", "SPEED_HIGH", "CUT", "COPY",
    "PASTE", "DELETE", "SAVE", "EDIT", "ADD", "HOME",
]

ACTION_TYPES = [
    ("open", "打开文件夹"),
    ("url", "打开网址"),
    ("run", "运行程序"),
]


def dock_path() -> Path:
    return config_dir() / DOCK_FILE


def load_dock_cfg() -> dict:
    path = dock_path()
    if not path.exists():
        return {"buttons": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"buttons": []}
    if not isinstance(data, dict) or not isinstance(data.get("buttons"), list):
        return {"buttons": []}
    buttons = []
    for b in data["buttons"]:
        if not isinstance(b, dict) or not b.get("name"):
            continue
        buttons.append({
            "name": str(b.get("name", "")),
            "icon": str(b.get("icon", "FOLDER")),
            "action": str(b.get("action", "open")),
            "target": str(b.get("target", "")),
            "preview": bool(b.get("preview", True)),
        })
    return {"buttons": buttons}


def save_dock_cfg(cfg: dict) -> None:
    path = dock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- U 盘

def list_removable_drives() -> list[dict]:
    """当前挂载的可移动存储：[{path, label, total, free}]。"""
    if sys.platform.startswith("win"):
        return _windows_drives()
    return _linux_drives()


def _windows_drives() -> list[dict]:
    import ctypes

    k32 = ctypes.windll.kernel32
    mask = k32.GetLogicalDrives()
    out = []
    for i, letter in enumerate(string.ascii_uppercase):
        if not (mask & (1 << i)):
            continue
        root = f"{letter}:\\"
        if k32.GetDriveTypeW(root) != 2:        # DRIVE_REMOVABLE
            continue
        label = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        ok = k32.GetVolumeInformationW(root, label, 261, None, None, None, fs, 261)
        total = free = 0
        try:
            avail = ctypes.c_ulonglong(0)
            total_b = ctypes.c_ulonglong(0)
            free_b = ctypes.c_ulonglong(0)
            k32.GetDiskFreeSpaceExW(root, ctypes.byref(avail),
                                    ctypes.byref(total_b), ctypes.byref(free_b))
            total, free = total_b.value, free_b.value
        except Exception:
            pass
        out.append({
            "path": root,
            "label": (label.value if ok and label.value else f"{letter} 盘"),
            "total": total,
            "free": free,
        })
    return out


def _linux_drives() -> list[dict]:
    out = []
    for base in (Path("/run/media") / os.environ.get("USER", ""), Path("/media")):
        if not base.is_dir():
            continue
        for p in sorted(base.iterdir()):
            if not p.is_dir():
                continue
            # /media/xxx/挂载点 或 /run/media/user/挂载点
            if base == Path("/media") and p.name == os.environ.get("USER"):
                for q in sorted(p.iterdir()):
                    if q.is_dir():
                        out.append(_drive_info(q))
                continue
            out.append(_drive_info(p))
    return out


def _drive_info(path: Path) -> dict:
    total = free = 0
    try:
        st = os.statvfs(path)
        total = st.f_frsize * st.f_blocks
        free = st.f_frsize * st.f_bavail
    except OSError:
        pass
    return {"path": str(path), "label": path.name, "total": total, "free": free}


def fmt_size(n: int) -> str:
    if n <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return ""


# ---------------------------------------------------------------- 预览与打开

def iter_dir(path: str) -> list[dict]:
    """目录条目：[{name, path, is_dir, size}]，供 dock 内嵌列表用。"""
    p = Path(path)
    if not p.is_dir():
        raise NotADirectoryError(path)
    out = []
    for e in p.iterdir():
        try:
            is_dir = e.is_dir()
            size = 0 if is_dir else e.stat().st_size
        except OSError:
            is_dir, size = False, 0
        out.append({"name": e.name, "path": str(e), "is_dir": is_dir, "size": size})
    return out


def list_dir_preview(path: str, limit: int = 14) -> list[dict]:
    """目录前几项，给悬浮预览用。"""
    p = Path(path)
    if not p.is_dir():
        return []
    items = []
    try:
        entries = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
    except OSError:
        return []
    for e in entries[:limit]:
        try:
            size = e.stat().st_size if e.is_file() else 0
        except OSError:
            size = 0
        items.append({"name": e.name, "is_dir": e.is_dir(), "size": size})
    return items


def open_path(path: str) -> bool:
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)          # noqa: S606
        else:
            subprocess.Popen(["xdg-open", path])
        return True
    except Exception:
        return False


def run_target(target: str) -> bool:
    try:
        if sys.platform.startswith("win"):
            subprocess.Popen(target, shell=True)
        else:
            subprocess.Popen(target, shell=True)
        return True
    except Exception:
        return False

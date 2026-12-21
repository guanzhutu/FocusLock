"""使用時間（Screen Time）：記錄與讀取。

由桌面小幫手（agent.py）每秒記錄「前景程式」，如果是瀏覽器再記到網域。
每天一個檔案：%LOCALAPPDATA%\\FocusLock\\usage\\YYYY-MM-DD.json，只存在本機。
只記程式名稱、網域、秒數，不記網頁標題或內容。

什麼時候算「正在使用」：
* 5 分鐘內有碰鍵盤 / 滑鼠，或
* 前景視窗是全螢幕（例如看影片），或
* 系統被要求保持螢幕開啟（例如播放影片）
鎖定畫面、沒有前景視窗時不計。
"""
from __future__ import annotations

import ctypes
import json
import os
from ctypes import wintypes
from datetime import date, datetime, timedelta
from pathlib import Path

from focuslock.i18n import t

from focuslock.common import DEV, data_dir

IDLE_LIMIT = 300          # 秒；超過這麼久沒輸入就不計時（全螢幕 / 播放影片除外）
MAX_STEP = 5.0            # 兩次記錄間隔超過這個值（例如睡眠喚醒）就只算這麼多
FLUSH_EVERY = 30.0        # 每 30 秒寫一次檔
NOT_COUNTED = {"", "lockapp.exe", "logonui.exe"}


def usage_dir() -> Path:
    d = (data_dir() / "usage") if DEV else Path(os.environ["LOCALAPPDATA"]) / "FocusLock" / "usage"
    d.mkdir(parents=True, exist_ok=True)
    return d


def empty_day(day: str) -> dict:
    return {"date": day, "total": 0.0, "apps": {}, "sites": {}, "names": {}}


def load_day(day: str, folder: Path | None = None) -> dict:
    p = (folder or usage_dir()) / f"{day}.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        base = empty_day(day)
        base.update({k: d[k] for k in base if k in d})
        return base
    except (FileNotFoundError, ValueError):
        return empty_day(day)


def save_day(d: dict, folder: Path | None = None) -> None:
    folder = folder or usage_dir()
    p = folder / f"{d['date']}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def recorded_days(folder: Path | None = None) -> list[str]:
    return sorted(p.stem for p in (folder or usage_dir()).glob("????-??-??.json"))


def last_n_days(n: int, today: date | None = None) -> list[str]:
    today = today or date.today()
    return [(today - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


def fmt(sec: float) -> str:
    m = int(sec // 60)
    h, m = divmod(m, 60)
    if h:
        return t("{h} 小時 {m} 分", h=h, m=m)
    return t("{m} 分", m=m) if m else (t("< 1 分") if sec > 0 else t("0 分"))


def top(d: dict, key: str, n: int = 10) -> list[tuple[str, float]]:
    return sorted(d.get(key, {}).items(), key=lambda kv: -kv[1])[:n]


# ------------------------------------------------------------------ 系統狀態
class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


_u32 = ctypes.WinDLL("user32")
_k32 = ctypes.WinDLL("kernel32")
_powr = ctypes.WinDLL("powrprof")
_ver = ctypes.WinDLL("version")
_u32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
_k32.GetTickCount.restype = wintypes.DWORD
_u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_u32.MonitorFromWindow.restype = wintypes.HANDLE
_u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
_u32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
_ver.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p]
_ver.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
_ver.VerQueryValueW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                ctypes.POINTER(wintypes.UINT)]
_powr.CallNtPowerInformation.argtypes = [ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG]
_u32.GetShellWindow.restype = wintypes.HWND
_u32.GetDesktopWindow.restype = wintypes.HWND


def idle_seconds() -> float:
    li = _LASTINPUTINFO(cbSize=ctypes.sizeof(_LASTINPUTINFO))
    if not _u32.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    return ((_k32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0


def display_required() -> bool:
    st = wintypes.ULONG()
    if _powr.CallNtPowerInformation(16, None, 0, ctypes.byref(st), ctypes.sizeof(st)) != 0:  # SystemExecutionState
        return False
    return bool(st.value & 0x2)   # ES_DISPLAY_REQUIRED


def is_fullscreen(hwnd) -> bool:
    if not hwnd or hwnd in (_u32.GetShellWindow(), _u32.GetDesktopWindow()):
        return False
    r = wintypes.RECT()
    mi = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
    mon = _u32.MonitorFromWindow(hwnd, 2)
    if not _u32.GetWindowRect(hwnd, ctypes.byref(r)) or not _u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
        return False
    m = mi.rcMonitor
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom


# ------------------------------------------------------------------ 螢幕上看得到的視窗
COVER_STOP = 0.6     # 一個視窗蓋住螢幕這麼多 → 它後面的視窗當作看不到
COVER_MIN = 0.2      # 比這小的視窗（小工具、通知、子母畫面以外的小框）不算
SHELL_CLASSES = {"Progman", "WorkerW"}   # 桌面：碰到就表示這個螢幕後面沒有視窗了（工作列太小，本來就不算）
_dwm = ctypes.WinDLL("dwmapi")
_dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
_u32.IsIconic.argtypes = [wintypes.HWND]
_u32.IsWindowVisible.argtypes = [wintypes.HWND]
_u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
_u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_u32.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]


def pick_visible(windows) -> list:
    """windows：由上到下（z-order）的 (hwnd, 螢幕, 蓋住螢幕的比例, 是否桌面)。
    回傳每個螢幕上看得到的視窗：從最上層往下，蓋住 COVER_MIN 以上的都算，碰到蓋住 COVER_STOP 以上的
    （例如最大化）或桌面就停；後面的被擋住，看不到。"""
    done, out = set(), []
    for hwnd, mon, cover, shell in windows:
        if mon in done:
            continue
        if shell:
            done.add(mon)
            continue
        if cover < COVER_MIN:
            continue
        out.append(hwnd)
        if cover >= COVER_STOP:
            done.add(mon)
    return out


def _cloaked(hwnd) -> bool:
    v = wintypes.DWORD()
    if _dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(v), ctypes.sizeof(v)) != 0:   # DWMWA_CLOAKED
        return False
    return bool(v.value)


def visible_windows() -> list:
    """所有螢幕上「看得到」的視窗（縮小、隱藏、其他虛擬桌面、工具視窗、被擋住的都不算）。"""
    rows = []

    def cb(hwnd, _):
        if not _u32.IsWindowVisible(hwnd) or _u32.IsIconic(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(64)
        _u32.GetClassNameW(hwnd, buf, 64)
        shell = buf.value in SHELL_CLASSES
        if not shell:
            ex = _u32.GetWindowLongW(hwnd, -20)              # GWL_EXSTYLE
            if ex & 0x80 or ex & 0x20:                       # WS_EX_TOOLWINDOW（浮動計時器）/ WS_EX_TRANSPARENT
                return True
            if not _u32.GetWindowTextLengthW(hwnd) or _cloaked(hwnd):
                return True
        r = wintypes.RECT()
        mi = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        mon = _u32.MonitorFromWindow(hwnd, 2)
        if not _u32.GetWindowRect(hwnd, ctypes.byref(r)) or not _u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            return True
        m = mi.rcMonitor
        w = max(0, min(r.right, m.right) - max(r.left, m.left))
        h = max(0, min(r.bottom, m.bottom) - max(r.top, m.top))
        area = max(1, (m.right - m.left) * (m.bottom - m.top))
        rows.append((hwnd, mon, w * h / area, shell))
        return True
    try:
        _u32.EnumWindows(_ENUM(cb), 0)
    except OSError:
        return []
    return pick_visible(rows)


def file_description(path: str) -> str:
    """讀執行檔的「檔案描述」，例如 chrome.exe → Google Chrome。"""
    try:
        size = _ver.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not _ver.GetFileVersionInfoW(path, 0, size, buf):
            return ""
        ptr, ln = ctypes.c_void_p(), wintypes.UINT()
        if not _ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(ln)) or not ln.value:
            return ""
        lang, cp = ctypes.cast(ptr, ctypes.POINTER(wintypes.WORD * 2)).contents
        for code in (f"{lang:04x}{cp:04x}", "040904b0", "040904e4"):
            if _ver.VerQueryValueW(buf, f"\\StringFileInfo\\{code}\\FileDescription",
                                   ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                return ctypes.wstring_at(ptr, ln.value).rstrip("\x00").strip()
    except OSError:
        pass
    return ""


# ------------------------------------------------------------------ 記錄
class Tracker:
    """每次 tick 把距離上次 tick 的時間記到目前的前景程式 / 網站上。"""

    def __init__(self, folder: Path | None = None, clock=datetime.now):
        self.folder = folder
        self.clock = clock
        self.day = self.clock().date().isoformat()
        self.data = load_day(self.day, folder)
        self.last_tick: float | None = None
        self.last_flush = float("-inf")
        self.dirty = False

    def add(self, now: float, exe: str, site: str, active: bool, display_name: str = "") -> float:
        """記錄並回傳這次實際算進去的秒數（沒算則 0）。"""
        dt = 0.0 if self.last_tick is None else min(max(now - self.last_tick, 0.0), MAX_STEP)
        self.last_tick = now
        day = self.clock().date().isoformat()
        if day != self.day:                      # 過了午夜：存下昨天，開新的一天
            self.flush(now)
            self.day, self.data = day, load_day(day, self.folder)
        counted = 0.0
        if active and dt and exe not in NOT_COUNTED:
            counted = dt
            d = self.data
            d["total"] += dt
            d["apps"][exe] = d["apps"].get(exe, 0.0) + dt
            if display_name and exe not in d["names"]:
                d["names"][exe] = display_name
            if site:
                d["sites"][site] = d["sites"].get(site, 0.0) + dt
            self.dirty = True
        if now - self.last_flush >= FLUSH_EVERY:
            self.flush(now)
        return counted

    def add_visible(self, exe: str, site: str, dt: float, display_name: str = "") -> None:
        """前景以外、但顯示在螢幕上的視窗（例如另一個螢幕的影片）：算進程式 / 網站，不加總時間（總時間是人坐在電腦前的時間）。"""
        if dt <= 0:
            return
        d = self.data
        if exe and exe not in NOT_COUNTED:
            d["apps"][exe] = d["apps"].get(exe, 0.0) + dt
            if display_name and exe not in d["names"]:
                d["names"][exe] = display_name
        if site:
            d["sites"][site] = d["sites"].get(site, 0.0) + dt
        self.dirty = True

    def flush(self, now: float) -> None:
        self.last_flush = now
        if self.dirty:
            save_day(self.data, self.folder)
            self.dirty = False

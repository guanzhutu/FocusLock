"""系統匣圖示（由小幫手 agent.py 執行）：顯示目前狀態與每日額度剩餘，右鍵選單快速開介面 / 換時間 / 額度券。

只用 Win32 API（ctypes），不需要額外套件。沒有「結束」選項：小幫手要一直在背景執行。
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from focuslock.i18n import t

log = logging.getLogger("focuslock.agent")

u32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WM_DESTROY, WM_COMMAND, WM_NULL = 0x0002, 0x0111, 0x0000
WM_LBUTTONUP, WM_RBUTTONUP, WM_APP = 0x0202, 0x0205, 0x8000
WM_TRAY = WM_APP + 1
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_GRAYED, MF_SEPARATOR = 0x0, 0x1, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
SW_RESTORE = 9
GUI_TITLE = "FocusLock 專注鎖"
GUI_TITLES = (GUI_TITLE, "FocusLock")     # 中文 / 英文介面的視窗標題

ICON_DIR = Path(__file__).resolve().parent / "icons"


class GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD), ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


u32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.DefWindowProcW.restype = LRESULT
u32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
u32.CreateWindowExW.restype = wintypes.HWND
u32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
u32.LoadImageW.restype = wintypes.HANDLE
u32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
u32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               wintypes.HWND, wintypes.LPVOID]
u32.CreatePopupMenu.restype = wintypes.HMENU
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
u32.FindWindowW.restype = wintypes.HWND
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
k32.GetModuleHandleW.restype = wintypes.HMODULE


def _fmt_left(sec: float) -> str:
    sec = max(0, int(sec))
    if sec < 60:
        return t("{n} 秒", n=sec)
    m = sec // 60
    return t("{h} 小時 {m} 分", h=m // 60, m=m % 60) if m >= 60 else t("{m} 分", m=m)


def describe(st: dict | None) -> tuple[str, list[str], bool, bool]:
    """(標題, 額度各行, 是否封鎖中, 有沒有用完的額度)。給選單和提示文字用（不需要視窗，方便測試）。"""
    if not st:
        return t("FocusLock：背景引擎沒有在執行"), [], False, False
    from focuslock.catalog import app_label, site_label
    enforcing = bool(st.get("enforcing", st.get("locked")))
    if enforcing:
        head = (t("🔒 封鎖中　剩 {left}", left=_fmt_left(st.get("remaining", 0))) if st.get("locked")
                else t("🔒 額度用完（封鎖中）"))
    else:
        head = t("🔓 自由時間")
    lines, out = [], False
    tot = st.get("allowance_total")
    if tot:                                    # 共用總額度放第一行
        if tot.get("exhausted"):
            lines.append(t("{name}　已用完", name=t("共用總額度")))
            out = True
        else:
            lines.append(t("{name}　剩 {left}", name=t("共用總額度"),
                           left=_fmt_left(tot.get("limit", tot["minutes"] * 60) - tot.get("used", 0))))
    for a in st.get("allowances", []):
        name = (site_label(a["target"]) if a["kind"] == "site" else app_label(a["target"])) or a["target"]
        left = a.get("limit", a["minutes"] * 60) - a.get("used", 0)
        if a.get("exhausted"):
            lines.append(t("{name}　已用完", name=name))
            out = out or bool(a.get("own_out", True))     # 被總額度封鎖的項目不另外算（券要用在總額度）
        elif not a.get("enforced", True):     # 只看總額度：個別項目只顯示已用
            lines.append(t("{name}　已用 {used}", name=name, used=_fmt_left(a.get("used", 0))))
        else:
            lines.append(t("{name}　剩 {left}", name=name, left=_fmt_left(left)))
    return head, lines, enforcing, out


def tooltip(st: dict | None) -> str:
    head, lines, _, _ = describe(st)
    text = t("FocusLock　") + head.replace("🔒 ", "").replace("🔓 ", "")
    if lines:
        text += "\n" + "\n".join(lines[:4]) + ("\n…" if len(lines) > 4 else "")
    return text[:127]


def request_path() -> Path:
    if os.environ.get("FOCUSLOCK_DEV") == "1":
        return Path(__file__).resolve().parent.parent / "dev_data" / "gui_request.json"
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FocusLock" / "gui_request.json"


def open_gui(action: str = "open") -> None:
    """已經開著就叫到前面（並請它做 action）；沒開就啟動介面。"""
    p = request_path()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"action": action, "ts": time.time()}), encoding="utf-8")
    except OSError:
        pass
    hwnd = None
    for title in GUI_TITLES:
        hwnd = hwnd or u32.FindWindowW(None, title)
    if hwnd:
        u32.ShowWindow(hwnd, SW_RESTORE)
        u32.SetForegroundWindow(hwnd)
        return
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-10] + "pythonw.exe"
    gui = str(Path(__file__).resolve().parent / "gui.py")
    try:
        subprocess.Popen([exe, gui, "--do", action], close_fds=True)
    except OSError as e:
        log.info("開啟介面失敗：%s", e)


class Tray:
    MENU = {1: "open", 2: "earn", 3: "atoken", 4: "usage"}

    def __init__(self, overlay=None):
        self.overlay = overlay                 # 浮動小計時器（選單可以開關）
        self.status: dict | None = None
        self.enforcing = None
        self.hwnd = None
        self._ready = threading.Event()
        self._icons = {}
        threading.Thread(target=self._run, daemon=True, name="tray").start()

    # ---- 給小幫手主迴圈呼叫（任何執行緒都可以）----
    def update(self, st: dict | None) -> None:
        self.status = st
        if not self._ready.wait(3) or not self.hwnd:
            return
        _, _, enforcing, _ = describe(st)
        self._notify(NIM_MODIFY, enforcing)

    # ---- 圖示執行緒 ----
    def _icon(self, enforcing: bool):
        key = bool(enforcing)
        if key not in self._icons:
            size = u32.GetSystemMetrics(49) or 16           # SM_CXSMICON
            path = ICON_DIR / ("tray_lock.ico" if key else "tray_free.ico")
            h = u32.LoadImageW(None, str(path), IMAGE_ICON, size, size, LR_LOADFROMFILE) if path.exists() else None
            self._icons[key] = h or u32.LoadIconW(None, ctypes.c_void_p(32512))   # IDI_APPLICATION
        return self._icons[key]

    def _notify(self, msg: int, enforcing: bool) -> None:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self._icon(enforcing)
        nid.szTip = tooltip(self.status)
        shell32.Shell_NotifyIconW(msg, ctypes.byref(nid))

    def _run(self) -> None:
        try:
            self._create_window()
        except Exception as e:                 # 系統匣失敗不影響封鎖
            log.info("系統匣圖示建立失敗：%s", e)
            self._ready.set()
            return
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))

    def _create_window(self) -> None:
        hinst = k32.GetModuleHandleW(None)
        self._wndproc = WNDPROC(self._proc)       # 保留參照，否則會被回收
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = "FocusLockTray"
        u32.RegisterClassW(ctypes.byref(wc))
        self._taskbar_created = u32.RegisterWindowMessageW("TaskbarCreated")
        self.hwnd = u32.CreateWindowExW(0, "FocusLockTray", "FocusLock tray", 0, 0, 0, 0, 0, None, None, hinst, None)
        _, _, enforcing, _ = describe(self.status)
        self._notify(NIM_ADD, enforcing)
        self._ready.set()

    def _proc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAY:
                if lparam == WM_LBUTTONUP:
                    open_gui("open")
                elif lparam == WM_RBUTTONUP:
                    self._menu()
                return 0
            if msg == self._taskbar_created:        # 檔案總管重新啟動 → 重新放回圖示
                self._notify(NIM_ADD, describe(self.status)[2])
                return 0
            if msg == WM_DESTROY:
                self._notify(NIM_DELETE, False)
                u32.PostQuitMessage(0)
                return 0
        except Exception as e:
            log.info("系統匣錯誤：%s", e)
        return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def menu_items(self) -> list[tuple[int, str, bool]]:
        """[(id, 文字, 能不能按)]；id 0 = 只顯示，-1 = 分隔線。"""
        st = self.status
        head, lines, _, out = describe(st)
        items = [(0, head, False)] + [(0, "　" + ln, False) for ln in lines]
        items.append((-1, "", False))
        items.append((1, t("開啟 FocusLock"), True))
        items.append((2, t("🎓 換時間…"), bool(st)))
        left = (st or {}).get("allowance_tokens_left", 0)
        items.append((3, t("🎟 使用額度券…（本週剩 {n} 張）", n=left) if out else t("🎟 額度券（目前沒有用完的額度）"),
                      bool(st) and out))
        items.append((4, t("📊 使用時間"), True))
        ov = getattr(self, "overlay", None)
        if ov is not None:
            items.append((-1, "", False))
            items.append((5, ("✓ " if ov.enabled else "　") + t("浮動計時器（剩 10 分鐘時出現在右下角）"), True))
        return items

    def _menu(self) -> None:
        m = u32.CreatePopupMenu()
        for i, text, enabled in self.menu_items():
            if i == -1:
                u32.AppendMenuW(m, MF_SEPARATOR, 0, None)
            else:
                u32.AppendMenuW(m, MF_STRING | (0 if enabled else MF_GRAYED), i or 999, text)
        pt = wintypes.POINT()
        u32.GetCursorPos(ctypes.byref(pt))
        u32.SetForegroundWindow(self.hwnd)          # 不先設前景，點選單外面時選單不會消失
        cmd = u32.TrackPopupMenu(m, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, self.hwnd, None)
        u32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        u32.DestroyMenu(m)
        if cmd in self.MENU:
            open_gui(self.MENU[cmd])
        elif cmd == 5 and self.overlay is not None:
            self.overlay.set_enabled(not self.overlay.enabled)
            log.info("浮動計時器：%s", "開" if self.overlay.enabled else "關")

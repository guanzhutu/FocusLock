"""浮動小計時器（由小幫手 agent.py 執行）：前景是有每日額度的網站 / 程式、而且剩 10 分鐘以內時，
在螢幕右下角顯示「YouTube 剩 8:42」。

- 永遠在最上層、半透明、滑鼠點擊會穿過去、不搶焦點、不出現在工作列
- 剩 5 分鐘以內變紅色
- 只用 Win32 API（ctypes），不需要額外套件；畫面在自己的執行緒，不會拖慢封鎖
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import threading
from ctypes import wintypes
from pathlib import Path

from focuslock.i18n import t

log = logging.getLogger("focuslock.agent")

SHOW_SECONDS = 10 * 60          # 剩這麼多以內才出現（平常不打擾）
SHOW_SECONDS_TOTAL = 60 * 60    # 共用總額度：剩 60 分鐘以內就出現（好幾個網站共用，早點看到剩多少）
WARN_SECONDS = 5 * 60           # 剩這麼多以內變紅色


# ---------------------------------------------------------------- 要顯示什麼（不需要視窗，方便測試）
def fmt_left(sec: float) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def timer_text(exe: str, site: str, allowances, extra_sites=None, extra_apps=None, exceptions=(), total=None):
    """前景是 exe（網站 site）時要顯示的文字：(文字, 是否快用完)；跟額度無關就回 None。"""
    best = timer_best(exe, site, allowances, extra_sites, extra_apps, exceptions, total)
    return format_timer(best) if best else None


def format_timer(best) -> tuple[str, bool]:
    left, name = best
    return t("{name}　剩 {left}", name=name, left=fmt_left(left)), left <= WARN_SECONDS


def timer_best(exe: str, site: str, allowances, extra_sites=None, extra_apps=None, exceptions=(), total=None):
    """視窗是 exe（網站 site）時要倒數的 (剩幾秒, 名稱)；跟額度無關或還不用顯示就回 None。
    extra_*：小幫手已經記錄、引擎還不知道的使用量（還沒回報或剛回報還沒更新狀態）。
    total：引擎狀態裡的共用總額度；前景是任何額度項目時，總額度比較快用完就顯示「共用總額度　剩 8:42」。"""
    from focuslock.catalog import app_label, site_label
    from focuslock.core import site_matches, url_is_excepted

    def extra_for(a) -> float:
        if a["kind"] == "site":
            return sum(v for h, v in (extra_sites or {}).items()
                       if site_matches(h, a["target"]) and not url_is_excepted(h, exceptions))
        return (extra_apps or {}).get(a["target"], 0.0)

    best = None
    matched = False
    for a in allowances or []:
        if a.get("exhausted"):
            continue
        if a["kind"] == "site":
            if not site or not site_matches(site, a["target"]) or url_is_excepted(site, exceptions):
                continue
            extra = extra_for(a)
            name = site_label(a["target"]) or a["target"]
        else:
            if not exe or exe.lower() != a["target"].lower():
                continue
            extra = (extra_apps or {}).get(exe, 0.0)
            name = app_label(a["target"]) or a["target"]
        matched = True
        if not a.get("enforced", True):             # 共用總額度模式：個別分鐘數不算
            continue
        left = a.get("limit", a["minutes"] * 60) - a.get("used", 0) - extra
        if left > SHOW_SECONDS:                     # 各自額度：剩 10 分鐘以內才顯示
            continue
        if best is None or left < best[0]:          # 網站和瀏覽器程式都有額度時，顯示比較快用完的
            best = (left, name)
    if total and matched and not total.get("exhausted"):
        left = total.get("limit", total["minutes"] * 60) - total.get("used", 0) - sum(extra_for(a) for a in allowances)
        if left <= SHOW_SECONDS_TOTAL and (best is None or left < best[0]):   # 共用總額度：剩 60 分鐘以內就顯示
            best = (left, t("共用總額度"))
    return best


# ---------------------------------------------------------------- 設定（開 / 關）
def settings_path() -> Path:
    if os.environ.get("FOCUSLOCK_DEV") == "1":
        return Path(__file__).resolve().parent.parent / "dev_data" / "agent_settings.json"
    return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FocusLock" / "agent_settings.json"


def load_enabled() -> bool:
    try:
        return bool(json.loads(settings_path().read_text(encoding="utf-8")).get("overlay", True))
    except (OSError, ValueError):
        return True


def save_enabled(on: bool) -> None:
    p = settings_path()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d["overlay"] = bool(on)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- 視窗
u32 = ctypes.WinDLL("user32", use_last_error=True)
gdi = ctypes.WinDLL("gdi32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
WM_PAINT, WM_NCHITTEST, WM_APP = 0x000F, 0x0084, 0x8000
WM_REFRESH = WM_APP + 2
HTTRANSPARENT = -1
WS_POPUP = 0x80000000
WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_NOACTIVATE = 0x8, 0x80, 0x80000, 0x20, 0x08000000
LWA_ALPHA = 0x2
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x10, 0x40
DT_CALCRECT, DT_SINGLELINE, DT_VCENTER, DT_CENTER, DT_NOPREFIX = 0x400, 0x20, 0x4, 0x1, 0x800
TRANSPARENT_BK = 1


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL), ("rcPaint", wintypes.RECT),
                ("fRestore", wintypes.BOOL), ("fIncUpdate", wintypes.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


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
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.MonitorFromWindow.restype = wintypes.HMONITOR
u32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                             wintypes.UINT]
u32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.RECT), wintypes.UINT]
u32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH]
u32.GetDC.restype = wintypes.HDC
u32.BeginPaint.restype = wintypes.HDC
gdi.CreateFontW.restype = wintypes.HFONT
gdi.CreateSolidBrush.restype = wintypes.HBRUSH
gdi.SelectObject.restype = wintypes.HGDIOBJ
gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi.CreateRoundRectRgn.restype = wintypes.HRGN
k32.GetModuleHandleW.restype = wintypes.HMODULE
u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
u32.InvalidateRect.argtypes = [wintypes.HWND, wintypes.LPVOID, wintypes.BOOL]
u32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u32.GetDC.argtypes = [wintypes.HWND]
u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
u32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
u32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
u32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
gdi.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
gdi.DeleteObject.argtypes = [wintypes.HGDIOBJ]

BG, BG_WARN, FG = 0x2D241F, 0x2A47B5, 0xFFFFFF       # COLORREF 是 0x00BBGGRR：深灰藍、警告紅、白字


class Overlay:
    def __init__(self):
        self.text = ""
        self.warn = False
        self.target_hwnd = None            # 跟著哪個視窗所在的螢幕
        self.visible = False
        self.hwnd = None
        self.enabled = load_enabled()
        self._lock = threading.Lock()
        self._ready = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="overlay").start()

    # ---- 給小幫手呼叫 ----
    def show(self, text: str, warn: bool, fg_hwnd) -> None:
        with self._lock:
            if self.visible and text == self.text and warn == self.warn and fg_hwnd == self.target_hwnd:
                return
            self.text, self.warn, self.target_hwnd, self.visible = text, warn, fg_hwnd, True
        self._post()

    def hide(self) -> None:
        with self._lock:
            if not self.visible:
                return
            self.visible = False
        self._post()

    def set_enabled(self, on: bool) -> None:
        self.enabled = bool(on)
        save_enabled(self.enabled)
        if not on:
            self.hide()

    def _post(self):
        if self._ready.wait(2) and self.hwnd:
            u32.PostMessageW(self.hwnd, WM_REFRESH, 0, 0)

    # ---- 視窗執行緒 ----
    def _run(self):
        try:
            try:      # 這個執行緒用每個螢幕自己的 DPI，字才不會糊（不影響小幫手其他部分）
                u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:
                pass
            hinst = k32.GetModuleHandleW(None)
            self._wndproc = WNDPROC(self._proc)
            wc = WNDCLASSW()
            wc.lpfnWndProc = self._wndproc
            wc.hInstance = hinst
            wc.lpszClassName = "FocusLockOverlay"
            u32.RegisterClassW(ctypes.byref(wc))
            ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
            self.hwnd = u32.CreateWindowExW(ex, "FocusLockOverlay", "FocusLock timer", WS_POPUP,
                                            0, 0, 10, 10, None, None, hinst, None)
            u32.SetLayeredWindowAttributes(self.hwnd, 0, 230, LWA_ALPHA)
        except Exception as e:
            log.info("浮動計時器無法建立：%s", e)
            self._ready.set()
            return
        self._ready.set()
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))

    def _scale(self, hmon) -> float:
        try:
            x, y = wintypes.UINT(), wintypes.UINT()
            if ctypes.windll.shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(x), ctypes.byref(y)) == 0:
                return x.value / 96
        except Exception:
            pass
        return 1.0

    def _font(self, scale: float):
        return gdi.CreateFontW(-int(15 * scale), 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 5, 0, "Microsoft JhengHei UI")

    def _layout(self):
        with self._lock:
            text, visible, target = self.text, self.visible and self.enabled, self.target_hwnd
        if not visible or not text:
            u32.ShowWindow(self.hwnd, SW_HIDE)
            return
        hmon = u32.MonitorFromWindow(target, 2) if target else u32.MonitorFromWindow(None, 1)
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        u32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        scale = self._scale(hmon)
        self._cur_scale = scale
        hdc = u32.GetDC(self.hwnd)
        font = self._font(scale)
        old = gdi.SelectObject(hdc, font)
        rc = wintypes.RECT(0, 0, 0, 0)
        # 用「數字都當成 0」的寬度量大小：每秒跳數字時框框不會左右抖動
        probe = "".join("0" if c.isdigit() else c for c in text)
        u32.DrawTextW(hdc, probe, -1, ctypes.byref(rc), DT_CALCRECT | DT_SINGLELINE | DT_NOPREFIX)
        gdi.SelectObject(hdc, old)
        gdi.DeleteObject(font)
        u32.ReleaseDC(self.hwnd, hdc)
        w, h = rc.right + int(28 * scale), rc.bottom + int(14 * scale)
        margin = int(18 * scale)
        x, y = mi.rcWork.right - w - margin, mi.rcWork.bottom - h - margin
        u32.SetWindowPos(self.hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE | SWP_SHOWWINDOW)
        r = int(12 * scale)
        rgn = gdi.CreateRoundRectRgn(0, 0, w + 1, h + 1, r, r)
        u32.SetWindowRgn(self.hwnd, rgn, True)       # 系統接管 rgn，不用自己刪
        u32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        u32.InvalidateRect(self.hwnd, None, True)

    def _paint(self, hwnd):
        ps = PAINTSTRUCT()
        hdc = u32.BeginPaint(hwnd, ctypes.byref(ps))
        rc = wintypes.RECT()
        u32.GetClientRect(hwnd, ctypes.byref(rc))
        with self._lock:
            text, warn = self.text, self.warn
        brush = gdi.CreateSolidBrush(BG_WARN if warn else BG)
        u32.FillRect(hdc, ctypes.byref(rc), brush)
        gdi.DeleteObject(brush)
        font = self._font(getattr(self, "_cur_scale", 1.0))
        old = gdi.SelectObject(hdc, font)
        gdi.SetBkMode(hdc, TRANSPARENT_BK)
        gdi.SetTextColor(hdc, FG)
        u32.DrawTextW(hdc, text, -1, ctypes.byref(rc), DT_SINGLELINE | DT_VCENTER | DT_CENTER | DT_NOPREFIX)
        gdi.SelectObject(hdc, old)
        gdi.DeleteObject(font)
        u32.EndPaint(hwnd, ctypes.byref(ps))

    def _proc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_REFRESH:
                self._layout()
                return 0
            if msg == WM_PAINT:
                self._paint(hwnd)
                return 0
            if msg == WM_NCHITTEST:
                return HTTRANSPARENT                 # 滑鼠點擊穿過去
        except Exception as e:
            log.info("浮動計時器錯誤：%s", e)
        return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

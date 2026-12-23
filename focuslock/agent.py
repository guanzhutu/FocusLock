"""FocusLock 桌面小幫手（Python 版，只用標準函式庫）。

在使用者的登入工作階段以一般權限執行（引擎是 SYSTEM，碰不到桌面視窗）：
* 封鎖開始前就開著的封鎖網站，畫面不會自己消失；Instagram 這類有離線快取（service worker）的網站，
  就算重新整理也不會連網路，hosts 擋不到 → 偵測到就把分頁導到 FocusLock 的本機封鎖頁 blocked.html。
* 只在「切換視窗 / 切換分頁」時檢查（偵測前景視窗或標題改變），另外每 5 秒補檢查一次；
  沒成功就每 3 秒重試。
* 封鎖結束時：封鎖頁按「上一頁」回到原本的網站；顯示錯誤頁的封鎖網站自動重新整理。
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
from ctypes import POINTER, byref, c_void_p, wintypes
from logging.handlers import RotatingFileHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock.common import DEV, PORT, data_dir, send_request  # noqa: E402
from focuslock.usage import (IDLE_LIMIT, Tracker, display_required, file_description,  # noqa: E402
                             idle_seconds, is_fullscreen, visible_windows)
from focuslock.core import site_matches, url_is_excepted, url_matches_keyword  # noqa: E402
from focuslock.notify import AllowanceNotifier, notify  # noqa: E402
import threading  # noqa: E402
from urllib.parse import quote, unquote  # noqa: E402

BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe"}
POLL = 0.25            # 前景視窗 / 標題檢查間隔（只是讀兩個數值，幾乎不花資源）
STATUS_EVERY = 2.0     # 向引擎詢問封鎖狀態的間隔
PERIODIC = 5.0         # 封鎖中前景是瀏覽器時的補檢查間隔（同一視窗內換頁但標題沒變的情況）
RETRY = 3.0            # 導到封鎖頁沒成功就每 3 秒重試
TRACK_EVERY = 1.0      # 沒封鎖時，記錄使用時間的間隔
SITE_REREAD = 10.0     # 前景是瀏覽器時，至少每 10 秒重讀一次網址（同分頁內換網站）
REPORT_EVERY = 1.0     # 每秒把使用量增量回報給引擎（每日額度；只是本機一個小請求，引擎不寫檔）

log = logging.getLogger("focuslock.agent")
u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
ole32 = ctypes.WinDLL("ole32")
oleaut32 = ctypes.WinDLL("oleaut32")

u32.GetForegroundWindow.restype = wintypes.HWND
u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, POINTER(wintypes.DWORD)]
u32.IsWindowVisible.argtypes = [wintypes.HWND]
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
u32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, POINTER(wintypes.DWORD)]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.CreateMutexW.restype = wintypes.HANDLE
k32.CreateMutexW.argtypes = [c_void_p, wintypes.BOOL, wintypes.LPCWSTR]


# ------------------------------------------------------------------ 視窗
def window_text(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(512)
    u32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(64)
    u32.GetClassNameW(hwnd, buf, 64)
    return buf.value


_exe_cache: dict[int, tuple[str, str]] = {}


def exe_info(hwnd) -> tuple[str, str]:
    """(小寫執行檔名稱, 完整路徑)。"""
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(hwnd, byref(pid))
    if pid.value in _exe_cache:
        return _exe_cache[pid.value]
    info = ("", "")
    h = k32.OpenProcess(0x1000, False, pid.value)   # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if k32.QueryFullProcessImageNameW(h, 0, buf, byref(size)):
            info = (buf.value.rsplit("\\", 1)[-1].lower(), buf.value)
        k32.CloseHandle(h)
    if len(_exe_cache) > 500:
        _exe_cache.clear()
    _exe_cache[pid.value] = info
    return info


def exe_name(hwnd) -> str:
    return exe_info(hwnd)[0]


def is_browser(hwnd) -> bool:
    # Chrome_WidgetWin_1 也是 VS Code、Discord 等 Electron 程式的視窗類別，所以要再看執行檔名稱
    return bool(hwnd) and class_name(hwnd) == "Chrome_WidgetWin_1" and exe_name(hwnd) in BROWSERS


def browser_windows() -> list:
    out = []

    def cb(hwnd, _):
        if u32.IsWindowVisible(hwnd) and is_browser(hwnd):
            out.append(hwnd)
        return True
    u32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def key_combo(*vks) -> None:
    for vk in vks:
        u32.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        u32.keybd_event(vk, 0, 2, 0)


def post_back(hwnd) -> None:
    """對（可在背景的）視窗送「上一頁」（WM_APPCOMMAND / APPCOMMAND_BROWSER_BACKWARD），不會搶焦點。"""
    u32.PostMessageW(hwnd, 0x319, hwnd, 1 << 16)


BLOCK_PAGE = Path(__file__).resolve().with_name("blocked.html")


def is_block_page(url: str) -> bool:
    return "blocked.html" in url.lower() and "focuslock" in url.lower()


def block_page_url(host: str) -> str:
    """本機封鎖頁的網址；英文介面加上 &lang=en（blocked.html 會照這個顯示英文）。"""
    from focuslock import i18n
    url = BLOCK_PAGE.as_uri() + "?site=" + quote(host, safe="")
    return url + "&lang=en" if i18n.LANG == "en" else url


def go_block_page(reader, hwnd, host: str) -> bool:
    """把前景視窗目前的分頁導到 FocusLock 的本機封鎖頁（不經網路，網站的離線快取攔不到）。"""
    if u32.GetForegroundWindow() != hwnd:
        return False
    key_combo(0x11, 0x4C)                      # Ctrl+L：選取網址列
    time.sleep(0.15)
    if not reader.set_url(hwnd, block_page_url(host)):
        key_combo(0x1B)                        # Esc：還原網址列
        return False
    time.sleep(0.05)
    if u32.GetForegroundWindow() != hwnd:      # 使用者剛好切走了，不要把 Enter 送到別的程式
        return False
    key_combo(0x0D)                            # Enter
    return True


def post_f5(hwnd) -> None:
    """對（可在背景的）視窗送 F5，不會搶焦點。"""
    u32.PostMessageW(hwnd, 0x100, 0x74, 0x003F0001)
    u32.PostMessageW(hwnd, 0x101, 0x74, 0xC03F0001)


# ------------------------------------------------------------------ UI Automation（讀網址列）
class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, s: str) -> "GUID":
        g = cls()
        ole32.CLSIDFromString(s, byref(g))
        return g


class VARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                ("r3", ctypes.c_ushort), ("val", ctypes.c_ulonglong), ("val2", ctypes.c_ulonglong)]


ole32.CLSIDFromString.argtypes = [wintypes.LPCWSTR, POINTER(GUID)]
ole32.CoInitializeEx.argtypes = [c_void_p, wintypes.DWORD]
ole32.CoCreateInstance.argtypes = [POINTER(GUID), c_void_p, wintypes.DWORD, POINTER(GUID), POINTER(c_void_p)]
oleaut32.VariantClear.argtypes = [POINTER(VARIANT)]

# vtable 中的位置（IUnknown 佔 0~2）
_Release = ctypes.WINFUNCTYPE(wintypes.ULONG, c_void_p)
_ElementFromHandle = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_void_p, POINTER(c_void_p))           # IUIAutomation[6]
_CreatePropertyCondition = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, ctypes.c_int, VARIANT, POINTER(c_void_p))  # [23]
_FindFirst = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, ctypes.c_int, c_void_p, POINTER(c_void_p))   # Element[5]
_GetCurrentPropertyValue = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, ctypes.c_int, POINTER(VARIANT))  # Element[10]
_GetCurrentPattern = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, ctypes.c_int, POINTER(c_void_p))     # Element[16]
_SetValue = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_void_p)                                     # ValuePattern[3]
UIA_ValuePatternId = 10002
oleaut32.SysFreeString.argtypes = [c_void_p]
UIA_ClassNamePropertyId, UIA_ValueValuePropertyId = 30012, 30045
oleaut32.SysAllocString.restype = ctypes.c_void_p
oleaut32.SysAllocString.argtypes = [wintypes.LPCWSTR]
TreeScope_Descendants = 4


def _vfunc(obj: c_void_p, index: int, proto):
    vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
    return proto(vtbl[index])


def _release(obj: c_void_p) -> None:
    if obj and obj.value:
        _vfunc(obj, 2, _Release)(obj)


class AddressBarReader:
    def __init__(self):
        ole32.CoInitializeEx(None, 0x2)   # COINIT_APARTMENTTHREADED
        self.uia = c_void_p()
        ole32.CoCreateInstance(byref(GUID.parse("{ff48dba4-60ef-4201-aa87-54103eef594e}")), None, 1,
                               byref(GUID.parse("{30cbe57d-d9d0-452a-ab13-7ac5ac4825ee}")), byref(self.uia))
        if not self.uia.value:
            raise OSError("無法建立 UI Automation")
        # 只找網址列本身（Chrome / Edge / Brave 的類別名稱都是 OmniboxViewViews），不會抓到網頁裡的搜尋框
        name = ctypes.create_unicode_buffer("OmniboxViewViews")
        v = VARIANT(vt=8, val=oleaut32.SysAllocString(name))    # VT_BSTR
        self.edit_cond = c_void_p()
        _vfunc(self.uia, 23, _CreatePropertyCondition)(self.uia, UIA_ClassNamePropertyId, v, byref(self.edit_cond))
        oleaut32.VariantClear(byref(v))

    def set_url(self, hwnd, text: str) -> bool:
        """把網址列的文字換成 text（之後要按 Enter 才會前往）。"""
        el, edit, pat = c_void_p(), c_void_p(), c_void_p()
        try:
            _vfunc(self.uia, 6, _ElementFromHandle)(self.uia, hwnd, byref(el))
            if not el.value:
                return False
            _vfunc(el, 5, _FindFirst)(el, TreeScope_Descendants, self.edit_cond, byref(edit))
            if not edit.value:
                return False
            _vfunc(edit, 16, _GetCurrentPattern)(edit, UIA_ValuePatternId, byref(pat))
            if not pat.value:
                return False
            bstr = oleaut32.SysAllocString(text)
            try:
                _vfunc(pat, 3, _SetValue)(pat, bstr)
            finally:
                oleaut32.SysFreeString(bstr)
            return True
        except OSError:
            return False
        finally:
            _release(pat)
            _release(edit)
            _release(el)

    def url(self, hwnd) -> str:
        el, edit = c_void_p(), c_void_p()
        try:
            _vfunc(self.uia, 6, _ElementFromHandle)(self.uia, hwnd, byref(el))
            if not el.value:
                return ""
            _vfunc(el, 5, _FindFirst)(el, TreeScope_Descendants, self.edit_cond, byref(edit))
            if not edit.value:
                return ""
            v = VARIANT()
            _vfunc(edit, 10, _GetCurrentPropertyValue)(edit, UIA_ValueValuePropertyId, byref(v))
            s = ctypes.wstring_at(v.val) if v.vt == 8 and v.val else ""   # VT_BSTR
            oleaut32.VariantClear(byref(v))
            return s
        except OSError:
            return ""
        finally:
            _release(edit)
            _release(el)


# ------------------------------------------------------------------ 判斷
def url_host(url: str) -> str:
    u = url.strip().lower()
    if "://" in u:
        u = u.split("://", 1)[1]
    for sep in "/?#:":
        u = u.split(sep, 1)[0]
    return u[4:] if u.startswith("www.") else u


def matches(host: str, sites) -> bool:
    return "." in host and any(host == s or host.endswith("." + s) for s in sites)


def shows_error_page(title: str, host: str) -> bool:
    """錯誤頁的分頁標題就是網域本身（例如 "www.instagram.com - Google Chrome"）。"""
    t = title.lower()
    return t.startswith(host) or t.startswith("www." + host)


# ------------------------------------------------------------------ 主程式
def block_page_target(url: str) -> str:
    """封鎖頁網址中記錄的是哪個網站 / 關鍵字。"""
    return unquote(url.split("site=", 1)[1]).strip().lower() if "site=" in url else ""


class Agent:
    def __init__(self, tray: bool = True):
        self.reader = AddressBarReader()
        self.locked = False      # 引擎現在有沒有在封鎖任何東西
        self.sites: list[str] = []
        self.keywords: list[str] = []
        self.exceptions: list[str] = []
        base = data_dir() if DEV else Path(os.environ["LOCALAPPDATA"]) / "FocusLock"
        self.allow_notifier = AllowanceNotifier(base / "notified.json")
        # 每日額度：使用量增量，定期回報給引擎
        self.delta_sites: dict[str, float] = {}
        self.delta_apps: dict[str, float] = {}
        self.last_report = float("-inf")
        self.last_status = float("-inf")
        self.last_fg = (None, "")
        self.last_check = float("-inf")
        self.last_reload: dict[int, float] = {}
        self.pending = None      # 已嘗試導到封鎖頁、還沒成功的視窗
        # 使用時間
        self.tracker = Tracker()
        self.site_cache: dict = {}         # 瀏覽器視窗 → {"title", "site", "at"}（每個視窗各自記住目前的網站）
        self.app_names: dict[str, str] = {}
        # 浮動小計時器：引擎上次給的額度狀態 + 已經回報、但引擎狀態還沒反映的使用量
        self.allowances: list[dict] = []
        self.total: dict | None = None     # 共用總額度（引擎狀態的 allowance_total）
        self.unconfirmed_sites: dict[str, float] = {}
        self.unconfirmed_apps: dict[str, float] = {}
        self.overlay = None
        self.tray = None
        if tray:
            try:
                from focuslock.overlay import Overlay
                self.overlay = Overlay()
            except Exception as e:
                log.info("浮動計時器無法啟動：%s", e)
            try:
                from focuslock.tray import Tray
                self.tray = Tray(self.overlay)   # 系統匣圖示（失敗也不影響封鎖）
            except Exception as e:
                log.info("系統匣圖示無法啟動：%s", e)

    def _site_of(self, hwnd, title: str, now: float) -> str:
        """瀏覽器視窗目前分頁的網域。標題變了或過了 SITE_REREAD 秒才重讀網址列。
        全螢幕看影片時網址列不見、讀不到網址 → 沿用同一個視窗上次讀到的網站（不然整段影片都不算）。"""
        c = self.site_cache.get(hwnd)
        if c and c["title"] == title and now - c["at"] < SITE_REREAD:
            return c["site"]
        url = self.reader.url(hwnd)
        host = url_host(url)
        local = host in ("localhost",) or host.replace(".", "").isdigit()   # 127.0.0.1 等本機頁面不算網站
        site = host if ("." in host and not local and not is_block_page(url)) else ""
        if not url and c and c["site"] and is_fullscreen(hwnd):
            site = c["site"]
        if len(self.site_cache) > 50:
            self.site_cache = {h: v for h, v in self.site_cache.items() if now - v["at"] < 600}
        self.site_cache[hwnd] = {"title": title, "site": site, "at": now}
        return site

    def _member(self, kind: str, target: str) -> bool:
        """target 是不是今天共用總額度的成員。"""
        if not target or not self.total:
            return False
        for m in self.total.get("items", []):
            if m["kind"] != kind:
                continue
            if kind == "app" and target.lower() == m["target"].lower():
                return True
            if kind == "site" and site_matches(target, m["target"]) and not url_is_excepted(target, self.exceptions):
                return True
        return False

    def _add_delta(self, exe: str, site: str, dt: float) -> None:
        if exe:
            self.delta_apps[exe] = self.delta_apps.get(exe, 0.0) + dt
        if site:
            self.delta_sites[site] = self.delta_sites.get(site, 0.0) + dt

    def _visible(self, fg, now: float) -> list:
        """前景以外、但顯示在螢幕上的視窗（另一個螢幕、並排的視窗）：[(hwnd, exe, 網站, 執行檔路徑)]。"""
        out = []
        for h in visible_windows():
            if not h or h == fg:
                continue
            e, path = exe_info(h)
            if e:
                out.append((h, e, self._site_of(h, window_text(h), now) if is_browser(h) else "", path))
        return out

    def _count_visible(self, vis, exe: str, site: str, dt: float) -> None:
        """看得到的視窗也算：縮小或被擋住的不算。
        同一個程式 / 網站每秒只算一次；共用總額度的成員每秒最多扣一份（兩個螢幕都開分心網站，也只扣一秒）。"""
        seen_apps, seen_sites = {exe}, ({site} if site else set())
        member_used = self._member("app", exe) or self._member("site", site)
        for h, e, st, path in vis:
            e2 = e if e not in seen_apps else ""
            s2 = st if st and st not in seen_sites else ""
            if e2 and self._member("app", e2):
                e2, member_used = ("" if member_used else e2), True
            if s2 and self._member("site", s2):
                s2, member_used = ("" if member_used else s2), True
            if not e2 and not s2:
                continue
            if e2:
                seen_apps.add(e2)
                if e2 not in self.app_names:
                    self.app_names[e2] = file_description(path) if path else ""
            if s2:
                seen_sites.add(s2)
            self._add_delta(e2, s2, dt)
            self.tracker.add_visible(e2, s2, dt, self.app_names.get(e2, ""))

    def track(self, now: float) -> None:
        """記錄這一刻的前景程式（和瀏覽器網域）的使用時間；其他螢幕上看得到的視窗也一起算。"""
        fg = u32.GetForegroundWindow()
        exe, path = exe_info(fg) if fg else ("", "")
        site = self._site_of(fg, window_text(fg), now) if fg and is_browser(fg) else ""
        if exe and exe not in self.app_names:
            self.app_names[exe] = file_description(path) if path else ""
        active = bool(fg) and (idle_seconds() < IDLE_LIMIT or is_fullscreen(fg) or display_required())
        counted = self.tracker.add(now, exe, site, active, self.app_names.get(exe, ""))
        try:
            vis = self._visible(fg, now) if fg else []
        except Exception as e:              # 額外的視窗讀不到也不能影響前景的記錄
            log.info("讀不到其他看得到的視窗：%s", e)
            vis = []
        if counted:
            self._add_delta(exe, site, counted)
            self._count_visible(vis, exe, site, counted)
        if now - self.last_report >= REPORT_EVERY and (self.delta_apps or self.delta_sites):
            self.report_usage(now)
        self.update_overlay(fg, exe, site, vis)

    def quiet_below(self) -> float:
        """浮動計時器開著時，最後 10 分鐘交給計時器倒數，不再跳提醒通知（用完的通知照常）。"""
        if self.overlay and self.overlay.enabled:
            from focuslock.overlay import SHOW_SECONDS
            return float(SHOW_SECONDS)
        return 0.0

    def update_overlay(self, fg, exe: str, site: str, vis=()) -> None:
        """前景或螢幕上看得到的視窗是有額度的網站 / 程式 → 右下角顯示剩餘時間（每秒更新，連還沒回報的秒數也算進去）。
        顯示在最快用完的那個視窗所在的螢幕。"""
        ov = self.overlay
        if not ov:
            return
        if not ov.enabled or not fg:
            ov.hide()
            return
        from focuslock.overlay import format_timer, timer_best
        es, ea = dict(self.unconfirmed_sites), dict(self.unconfirmed_apps)
        for k, v in self.delta_sites.items():
            es[k] = es.get(k, 0.0) + v
        for k, v in self.delta_apps.items():
            ea[k] = ea.get(k, 0.0) + v
        best, where = None, fg
        for h, e, st in [(fg, exe, site)] + [(v[0], v[1], v[2]) for v in vis]:
            b = timer_best(e, st, self.allowances, es, ea, self.exceptions, self.total)
            if b and (best is None or b[0] < best[0]):
                best, where = b, h
        if best:
            text, warn = format_timer(best)
            ov.show(text, warn, where)
        else:
            ov.hide()

    def report_usage(self, now: float) -> None:
        """把這段時間的使用量增量回報給引擎（給每日額度用）。引擎沒回應就留到下次一起送。"""
        self.last_report = now
        try:
            send_request({"cmd": "usage_report", "sites": self.delta_sites, "apps": self.delta_apps}, timeout=2)
        except OSError:
            # 留著下次再送，但每筆最多累積 2 分鐘（引擎也會擋掉超過的值）
            self.delta_sites = {k: min(v, 110.0) for k, v in self.delta_sites.items()}
            self.delta_apps = {k: min(v, 110.0) for k, v in self.delta_apps.items()}
            return
        for k, v in self.delta_sites.items():          # 引擎下次回狀態前，計時器先自己算進去
            self.unconfirmed_sites[k] = self.unconfirmed_sites.get(k, 0.0) + v
        for k, v in self.delta_apps.items():
            self.unconfirmed_apps[k] = self.unconfirmed_apps.get(k, 0.0) + v
        self.delta_sites, self.delta_apps = {}, {}

    def poll_status(self) -> bool:
        try:
            st = send_request({"cmd": "status"}, timeout=2)
        except OSError:
            if self.tray:
                self.tray.update(None)
            return False
        from focuslock.i18n import set_lang
        set_lang(st.get("lang", "zh"))                  # 通知、系統匣、浮動計時器跟著介面語言
        if self.tray:
            self.tray.update(st)
        self.allowances = list(st.get("allowances", []))     # 這份狀態已經包含之前回報的使用量
        self.total = st.get("allowance_total")
        self.unconfirmed_sites, self.unconfirmed_apps = {}, {}
        was_locked, old_sites, old_kws = self.locked, self.sites, self.keywords
        self.sites = list(st.get("active_sites", st.get("sites", [])))
        self.keywords = list(st.get("active_keywords", []))
        self.exceptions = list(st.get("exceptions", []))
        # 每日額度快用完 / 用完 → 右下角通知（背景執行，不拖慢封鎖）
        for title, body in self.allow_notifier.check(st.get("allowances", []), self.delta_sites,
                                                     self.delta_apps, self.exceptions,
                                                     day=st.get("allowance_day"), reset=st.get("allowance_reset", ""),
                                                     quiet_below=self.quiet_below(),
                                                     total=st.get("allowance_total")):
            log.info("通知：%s", body)
            threading.Thread(target=notify, args=(title, body), daemon=True).start()
        self.locked = bool(st.get("enforcing", st.get("locked"))) and bool(self.sites or self.keywords)
        if self.locked and not was_locked:
            log.info("偵測到封鎖開始（%d 個網站、%d 個關鍵字）", len(self.sites), len(self.keywords))
        removed_sites = [s for s in old_sites if s not in self.sites]
        removed_kws = [k for k in old_kws if k not in self.keywords]
        if removed_sites or removed_kws:
            log.info("偵測到解除封鎖：%s", "、".join(removed_sites + removed_kws))
            self.on_unblock(removed_sites, removed_kws)
        if not self.locked:
            self.last_reload.clear()
            self.pending = None
        return True

    def check_foreground(self, hwnd, now: float) -> None:
        self.last_check = now
        if not is_browser(hwnd):
            log.debug("前景不是瀏覽器（%s），略過", exe_name(hwnd) if hwnd else "無")
            return
        url = self.reader.url(hwnd)
        host = url_host(url)
        if is_block_page(url) or url_is_excepted(url, self.exceptions):   # 例外：永遠允許
            kw, site_hit = "", False
        else:
            kw = next((k for k in self.keywords if url_matches_keyword(url, k)), "")
            site_hit = matches(host, self.sites) and not shows_error_page(window_text(hwnd), host)
        log.debug("檢查 %s：網址=%r 封鎖網站=%s 關鍵字=%r 前景=%s", hwnd, host or "<讀不到>",
                  site_hit, kw, u32.GetForegroundWindow() == hwnd)
        if not (site_hit or kw):
            if self.pending == hwnd:
                self.pending = None
            return
        label = host if site_hit else kw
        if now - self.last_reload.get(hwnd, float("-inf")) < RETRY:
            self.pending = hwnd
            return
        self.last_reload[hwnd] = now
        self.pending = hwnd
        if go_block_page(self.reader, hwnd, label):
            log.info("已把 %s 分頁導到封鎖頁：%s", exe_name(hwnd), label)
        else:
            log.debug("導到封鎖頁失敗（%s），稍後重試", label)

    def on_unblock(self, sites, keywords) -> None:
        """有網站 / 關鍵字解除封鎖（可能只是其中一份清單結束）：
        封鎖頁是因為它們才出現的 → 按「上一頁」回到原本的網站；顯示錯誤頁的 → 重新整理。"""
        time.sleep(1.5)    # 等引擎把 hosts 還原、DNS 快取清掉
        freed = set(sites) | set(keywords)
        for hwnd in browser_windows():
            url = self.reader.url(hwnd)
            host = url_host(url)
            if is_block_page(url):
                target = block_page_target(url)
                if target in freed or any(site_matches(target, s) for s in sites) or not target:
                    post_back(hwnd)
                    log.info("解除封鎖，%s 分頁從封鎖頁回到原本的網站（%s）", exe_name(hwnd), target)
            elif matches(host, sites) and shows_error_page(window_text(hwnd), host):
                post_f5(hwnd)
                log.info("解除封鎖，重新整理 %s 分頁：%s", exe_name(hwnd), host)

    def step(self, now: float) -> float:
        """跑一輪，回傳下一輪前要睡幾秒。"""
        self.track(now)                  # 使用時間：不論有沒有封鎖都記錄
        if now - self.last_status >= STATUS_EVERY:
            self.last_status = now
            if not self.poll_status():
                return TRACK_EVERY       # 引擎沒在跑：照樣記錄使用時間，稍後再問
        if not self.locked:
            return TRACK_EVERY           # 沒封鎖：只記錄使用時間、定期問狀態
        fg = u32.GetForegroundWindow()
        fg_now = (fg, window_text(fg) if fg else "")
        if (fg_now != self.last_fg                                      # 切換視窗 / 分頁 / 換頁
                or (self.pending == fg and now - self.last_reload.get(fg, float("-inf")) >= RETRY)
                or (now - self.last_check >= PERIODIC and is_browser(fg))):
            self.check_foreground(fg, now)
        self.last_fg = fg_now
        return POLL

    def run(self) -> None:
        while True:
            time.sleep(self.step(time.monotonic()))


def main() -> None:
    k32.CreateMutexW(None, False, f"Local\\FocusLockAgent{PORT}")
    if ctypes.get_last_error() == 183:       # ERROR_ALREADY_EXISTS：已經有一個在跑
        return
    log_dir = data_dir() if DEV else Path(os.environ["LOCALAPPDATA"]) / "FocusLock"
    log_dir.mkdir(parents=True, exist_ok=True)
    h = RotatingFileHandler(log_dir / "agent.log", maxBytes=256_000, backupCount=1, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(h)
    # 診斷模式：環境變數 FOCUSLOCK_DEBUG=1，或 agent.log 旁邊有 debug.txt
    debug = os.environ.get("FOCUSLOCK_DEBUG") == "1" or (log_dir / "debug.txt").exists()
    log.setLevel(logging.DEBUG if debug else logging.INFO)
    log.info("小幫手啟動（%s）", "開發模式" if DEV else "正式")
    Agent().run()


if __name__ == "__main__":
    main()

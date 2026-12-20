"""Windows 右下角通知（Toast）。在使用者的登入工作階段呼叫（桌面小幫手）。

用 PowerShell 內建的 WinRT 通知 API，不需要安裝套件；失敗時改用置頂提示視窗（WTSSendMessage）。
"""
from __future__ import annotations

import ctypes
import os
import subprocess
from ctypes import wintypes
from xml.sax.saxutils import escape

from focuslock.i18n import t

CREATE_NO_WINDOW = 0x08000000
# PowerShell 已經註冊好的 AppUserModelID，不用另外註冊就能發通知
APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"

_PS = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($env:FL_TOAST_XML)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:FL_TOAST_APP).Show($toast)
"""


def toast(title: str, body: str, timeout: float = 15.0) -> bool:
    xml = ("<toast><visual><binding template='ToastGeneric'>"
           f"<text>{escape(title)}</text><text>{escape(body)}</text>"
           "</binding></visual><audio src='ms-winsoundevent:Notification.Reminder'/></toast>")
    env = dict(os.environ, FL_TOAST_XML=xml, FL_TOAST_APP=APP_ID)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", _PS], env=env, capture_output=True, timeout=timeout,
                           creationflags=CREATE_NO_WINDOW)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def popup(title: str, body: str, seconds: int = 20) -> bool:
    """備用：置頂提示視窗（不等待回應，seconds 秒後自動關閉）。"""
    wts = ctypes.WinDLL("wtsapi32")
    k32 = ctypes.WinDLL("kernel32")
    sid = wintypes.DWORD()
    if not k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
        return False
    resp = wintypes.DWORD()
    return bool(wts.WTSSendMessageW(None, sid.value, title, len(title) * 2, body, len(body) * 2,
                                    0x40 | 0x10000 | 0x40000, seconds, ctypes.byref(resp), False))


PERCENTS = (50, 25, 10)         # 剩下額度的幾 % 時通知
LAST_MINUTES = 5                # 最後一次：剩 5 分鐘（額度本身不到 5 分鐘就略過）
MIN_GAP = 2 * 60                # 跟下一次提醒相差不到 2 分鐘的百分比提醒就略過（保留比較晚的那個）


def thresholds_for(minutes: int) -> list[tuple[str, float]]:
    """這個額度要在哪些時間點通知：[(標記, 剩幾秒時)]，由大到小。
    從最後的「剩 5 分鐘」往前排；百分比提醒跟後面那一次太接近（差不到 2 分鐘）就跳過。"""
    total = minutes * 60.0
    kept = [(str(LAST_MINUTES), LAST_MINUTES * 60.0)] if LAST_MINUTES < minutes else []
    for p in sorted(PERCENTS):                  # 10% → 25% → 50%
        sec = total * p / 100
        later = kept[-1][1] if kept else 0.0
        if sec - later >= MIN_GAP:
            kept.append(("half" if p == 50 else f"p{p}", sec))
    return sorted(kept, key=lambda x: -x[1])


class AllowanceNotifier:
    """每日額度快用完時通知。每個門檻每天只通知一次；記錄存在檔案，小幫手重開也不會重複。"""

    def __init__(self, path, today=None):
        import json
        from datetime import date
        self.path = path
        self._today = today or (lambda: date.today().isoformat())
        self._json = json
        try:
            self.sent = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.sent = {}

    def _mark(self, day: str, target: str, key: str) -> bool:
        if self.sent.get("date") != day:
            self.sent = {"date": day, "keys": []}
        k = f"{target}|{key}"
        if k in self.sent["keys"]:
            return False
        self.sent["keys"].append(k)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(self._json.dumps(self.sent, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        return True

    def check(self, allowances, pending_sites=None, pending_apps=None, exceptions=(),
              day: str | None = None, reset: str = "", quiet_below: float = 0,
              total: dict | None = None) -> list[tuple[str, str]]:
        """allowances 是引擎狀態裡的額度（含 used / exhausted）；pending_* 是還沒回報給引擎的使用量。
        day：引擎的「額度日」（依重置時間）；reset：重置時間（給訊息用）。
        quiet_below：剩這麼多秒以內的提醒不跳通知（浮動計時器已經在倒數）；照樣標記，之後也不補發。
        total：引擎狀態裡的共用總額度（allowance_total）；門檻規則和個別額度一樣。"""
        from focuslock.catalog import app_label, site_label
        from focuslock.core import site_matches, url_is_excepted
        day = day or self._today()
        until = t("封鎖到 {reset} 重置", reset=reset) if reset and reset != "00:00" else t("封鎖到午夜")
        title = t("FocusLock 每日額度")
        out = []

        def pending(a) -> float:
            if a["kind"] == "site":
                return sum(v for h, v in (pending_sites or {}).items()
                           if site_matches(h, a["target"]) and not url_is_excepted(h, exceptions))
            return (pending_apps or {}).get(a["target"], 0.0)

        if total:
            used = float(total.get("used", 0)) + sum(pending(a) for a in allowances)
            out += self._one(day, "__total__", t("共用總額度"), total, used, title, until, quiet_below,
                             out_text=lambda limit: t("共用總額度（{limit} 分鐘）用完了，所有額度項目{until}。",
                                                      limit=limit, until=until))
        for a in allowances:
            if not a.get("enforced", True):           # 只看總額度：個別分鐘數不算，不提醒
                continue
            if a["kind"] == "site":
                name = site_label(a["target"]) or a["target"]
            else:
                name = app_label(a["target"]) or a["target"]
            own_out = a.get("own_out", a.get("exhausted"))
            if a.get("exhausted") and not own_out:    # 被總額度封鎖（總額度那邊已經通知）
                continue
            out += self._one(day, a["target"], name, dict(a, exhausted=own_out),
                             float(a.get("used", 0)) + pending(a), title, until, quiet_below)
        return out

    def _one(self, day, target, name, a, used, title, until, quiet_below, out_text=None) -> list[tuple[str, str]]:
        bonus = int(a.get("bonus", 0))
        limit_min = a["minutes"] + bonus           # 看影片換到的加時也算進上限
        sfx = (f"+{bonus}" if bonus else "") + (f"r{a['resets']}" if a.get("resets") else "")   # 加時 / 額度重置券後門檻重新計算
        left = limit_min * 60 - used
        if a.get("exhausted"):
            if self._mark(day, target, "out" + sfx):
                return [(title, out_text(limit_min) if out_text else
                         t("{name} 今天的 {limit} 分鐘用完了，{until}。", name=name, limit=limit_min, until=until))]
            return []
        if left <= 0:
            return []
        crossed = [(k + sfx, sec) for k, sec in thresholds_for(limit_min) if left <= sec]
        if not crossed:
            return []
        key, _ = min(crossed, key=lambda x: x[1])   # 一次跨過好幾個門檻時，只通知最接近的那個
        fresh = {k: self._mark(day, target, k) for k, _ in crossed}   # 比較大的門檻一起標記，避免之後補發
        if not (fresh[key] and dict(crossed)[key] > quiet_below):
            return []
        left_min = max(1, round(left / 60))
        if key.startswith("half"):
            return [(title, t("{name} 已經用了一半，今天剩 {left} 分鐘（額度 {limit} 分）。",
                              name=name, left=left_min, limit=limit_min))]
        if key.startswith("p"):
            pct = key[1:].split("+")[0].split("r")[0]
            return [(title, t("{name} 今天剩 {left} 分鐘（剩 {pct}%）。", name=name, left=left_min, pct=pct))]
        return [(title, t("{name} 今天剩 {left} 分鐘。", name=name, left=left_min))]


def notify(title: str, body: str) -> str:
    """先試右下角通知，不行再用提示視窗。回傳實際用的方式（"toast" / "popup" / ""）。"""
    if toast(title, body):
        return "toast"
    return "popup" if popup(title, body) else ""

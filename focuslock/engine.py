"""FocusLock 背景引擎。正式安裝後由工作排程器以 SYSTEM 身分執行。

* 監聽 127.0.0.1:PORT 接收 GUI 指令（同時當作「只能有一個引擎」的鎖）
* 封鎖期間每秒結束黑名單程式、每 2 秒檢查 hosts 是否被改回去
* 封鎖期間若排程工作被刪除，會自動重新建立
"""
from __future__ import annotations

import json
import logging
import os
import socketserver
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import blockers                                   # noqa: E402
from focuslock.common import DEV, EARN_PORT, PORT, TASK_NAME, data_dir, hosts_path  # noqa: E402
from focuslock.core import (EARN_MAX_VIDEO_SECONDS, EARN_MIN_VIDEO_SECONDS, Controller,  # noqa: E402
                            RuleError, State, describe_schedule)
from focuslock.earn import EARN_HOSTS, pick_bbc_episode, pick_elllo_lesson, pick_random  # noqa: E402
from focuslock.i18n import t                                     # noqa: E402

DATA = data_dir()
STATE_FILE = DATA / "state.json"
TASK_XML = DATA / "task.xml"

log = logging.getLogger("focuslock")
lock = threading.RLock()
ctl: Controller


def setup_logging() -> None:
    h = RotatingFileHandler(DATA / "engine.log", maxBytes=512_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    if DEV:
        log.addHandler(logging.StreamHandler())


def load_state() -> State:
    try:
        return State.from_dict(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return State()
    except Exception:
        log.exception("state.json 讀取失敗，嘗試備份檔")
        try:
            return State.from_dict(json.loads((DATA / "state.bak.json").read_text(encoding="utf-8")))
        except Exception:
            return State()


def save_state() -> None:
    with lock:
        text = json.dumps(ctl.s.to_dict(), ensure_ascii=False, indent=2)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    if STATE_FILE.exists():
        try:
            (DATA / "state.bak.json").write_text(STATE_FILE.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass
    os.replace(tmp, STATE_FILE)


# ------------------------------------------------------------------ IPC
def handle(msg: dict) -> dict:
    cmd = msg.get("cmd")
    extra: dict = {}
    if cmd == "earn_random":
        return earn_random(msg)
    if cmd == "earn_bbc":
        return earn_bbc(msg)
    if cmd == "earn_elllo":
        return earn_elllo(msg)
    with lock:
        try:
            if cmd == "status":
                pass
            elif cmd == "usage_report":                # 小幫手每秒回報使用量增量（不寫 log、不存檔，太頻繁）
                ctl.add_usage(msg.get("sites", {}), msg.get("apps", {}))
                return {"ok": True, **ctl.status()}
            elif cmd == "set_lists":                   # 舊版：只改預設清單
                ctl.set_lists(msg.get("sites", []), msg.get("apps", []), msg.get("keywords"))
                log.info("預設清單更新")
            elif cmd == "save_list":
                lid = ctl.save_list(msg.get("id"), msg.get("name", ""), msg.get("sites", []),
                                    msg.get("apps", []), msg.get("keywords", []))
                lst = ctl.get_list(lid)
                log.info("清單「%s」更新：%d 個網站、%d 個程式、%d 個關鍵字", lst["name"],
                         len(lst["sites"]), len(lst["apps"]), len(lst["keywords"]))
            elif cmd == "delete_list":
                name = ctl.list_name(msg.get("id"))
                ctl.delete_list(msg.get("id"))
                log.info("刪除清單「%s」", name)
            elif cmd == "start":
                ctl.start(msg.get("minutes", 0), msg.get("seconds", 0), until=bool(msg.get("until")),
                          lists=msg.get("lists"))
                log.info("倒數封鎖：%s，剩餘 %.0f 秒", "、".join(ctl.list_name(x) for x in msg.get("lists") or ["default"]),
                         ctl.remaining())
            elif cmd == "start_pomodoro":
                ctl.start_pomodoro(msg.get("work", 25), msg.get("break", 5), msg.get("rounds", 4), msg.get("lists"))
                p = ctl.s.pomodoro
                log.info("番茄鐘開始：專注 %d 分 / 休息 %d 分 × %d 輪", p["work"] // 60, p["break"] // 60, p["rounds"])
            elif cmd == "set_allowances":
                r = ctl.set_allowances(msg.get("items", []))
                log.info("每日額度更新：%d 個%s", len(ctl.s.allowances), "（有放寬，明天生效）" if r["pending"] else "")
            elif cmd == "save_profile":
                pid = ctl.save_profile(msg.get("id"), msg.get("name", ""), msg.get("items", []),
                                       msg["shared"] if "shared" in msg else ..., msg["mode"] if "mode" in msg else ...)
                p = ctl.get_profile(pid)
                log.info("額度方案「%s」更新：各自額度 %d 個項目；共用總額度 %d 分鐘 %d 個項目；使用 %s；今天：%s",
                         p["name"], len(p["items"]), p["shared"]["minutes"], len(p["shared"]["items"]),
                         p["mode"], ctl.s.allowance_mode)
            elif cmd == "set_shared":
                p = ctl.set_profile_shared(msg.get("id"), msg.get("minutes"), msg.get("items"), msg.get("mode"))
                log.info("共用總額度（方案「%s」）：%d 分鐘 %d 個項目；使用 %s；今天：%s", p["name"],
                         p["shared"]["minutes"], len(p["shared"]["items"]), p["mode"], ctl.s.allowance_mode)
            elif cmd == "delete_profile":
                ctl.delete_profile(msg.get("id"))
                log.info("刪除額度方案")
            elif cmd == "set_profile_days":
                ctl.set_profile_days(msg.get("days", []))
                log.info("額度方案套用日更新")
            elif cmd == "set_profile_override":
                ctl.set_profile_override(msg.get("profile"), msg.get("until"))
                ov = ctl.s.profile_override
                log.info("臨時切換：%s", f"{ctl.get_profile(ov['profile'])['name']} 到 {ov['until']}" if ov else "取消")
            elif cmd == "earn_open":
                nonce = ctl.earn_open(msg.get("kind", "site"), msg.get("target", ""), msg.get("method", "video"))
                log.info("換時間（%s）：開始（%s）", {"quiz": "英文測驗", "bbc": "BBC", "elllo": "ELLLO"}.get(msg.get("method"), "看影片"),
                         "共用總額度" if msg.get("kind") == "total" else msg.get("target"))
                extra = {"nonce": nonce, "url": f"http://127.0.0.1:{EARN_PORT}/earn?n={nonce}"}
            elif cmd == "quiz_start":
                extra = {"questions": ctl.quiz_start(msg.get("nonce", ""))}
            elif cmd == "quiz_submit":
                res = ctl.quiz_submit(msg.get("nonce", ""), msg.get("answers", []))
                log.info("英文測驗：%d/%d %s", res["correct"], res["total"],
                         "通過，+%d 分鐘" % res["bonus"] if res["passed"] else "沒通過")
                extra = {"result": res}
            elif cmd == "earn_cancel":
                ctl.earn_cancel(msg.get("nonce"))
                log.info("看影片換額度：取消")
            elif cmd == "set_allowance_reset":
                pending = ctl.set_allowance_reset(msg.get("value", ""))
                log.info("額度重置時間：%s", f"下次重置後改成 {pending}" if pending else f"維持 {ctl.s.allowance_reset}")
            elif cmd == "set_exceptions":
                ctl.set_exceptions(msg.get("items", []))
                log.info("例外更新：%s", "、".join(ctl.s.exceptions) or "（無）")
            elif cmd == "cancel_reservation":
                sc = ctl.cancel_reservation(msg.get("schedule", {}))
                log.info("用解鎖券取消預定封鎖：%s，本週剩 %d 張", describe_schedule(sc), ctl.unlock_tokens_left())
            elif cmd == "add_schedule":
                sc = ctl.add_schedule(msg.get("schedule", {}))
                log.info("新增定時封鎖：%s（%s）", describe_schedule(sc), ctl.list_name(sc["list"]))
            elif cmd == "set_schedules":
                ctl.set_schedules(msg.get("schedules", []))
                log.info("定時封鎖更新：%d 個", len(ctl.s.schedules))
            elif cmd == "use_allowance_token":
                a = ctl.use_allowance_token(msg.get("kind", "site"), msg.get("target", ""))
                log.info("使用額度重置券：%s，本週剩 %d 張", "共用總額度" if a["kind"] == "total" else a["target"],
                         ctl.allowance_tokens_left())
            elif cmd == "set_holidays":
                ctl.set_holidays(msg.get("countries", []), int(msg.get("as", 5)))
                log.info("國定假日：%s，套用%s的設定", "、".join(ctl.s.holiday_countries) or "不使用",
                         "週六" if ctl.s.holiday_as == 5 else "週日")
            elif cmd == "set_lang":
                ctl.set_lang(msg.get("lang", "zh"))
                log.info("介面語言：%s", ctl.s.lang)
            elif cmd == "use_token":
                ctl.use_token()
                log.info("使用重置券，本週剩 %d 張", ctl.tokens_left())
            else:
                return {"ok": False, "error": t("未知指令：{cmd}", cmd=cmd)}
        except RuleError as e:
            return {"ok": False, "error": str(e), **ctl.status()}
        st = ctl.status()
    if cmd != "status":
        save_state()
        enforce(force=True)
    return {"ok": True, **st, **extra}


def earn_bbc(msg: dict) -> dict:
    """隨機挑一集 BBC 6 Minute English（網路查詢不佔用鎖）。"""
    nonce = msg.get("nonce", "")
    with lock:
        try:
            ctl._earn_session(nonce)
        except RuleError as e:
            return {"ok": False, "error": str(e), **ctl.status()}
    ep = pick_bbc_episode()
    with lock:
        if not ep:
            return {"ok": False, "error": t("讀不到 BBC 的節目（可能是網路問題），請稍後再試"), **ctl.status()}
        try:
            ctl.earn_choose_bbc(nonce, ep)
        except RuleError as e:
            return {"ok": False, "error": str(e), **ctl.status()}
        log.info("換時間（BBC）：隨機選到「%s」", ep["title"])
        st = ctl.status()
    return {"ok": True, "episode": {"title": ep["title"], "url": ep["url"], "question": ep.get("question", "")}, **st}


def earn_elllo(msg: dict) -> dict:
    """隨機挑一課 ELLLO（網路查詢不佔用鎖）。"""
    nonce = msg.get("nonce", "")
    with lock:
        try:
            ctl._earn_session(nonce)
        except RuleError as e:
            return {"ok": False, "error": str(e), **ctl.status()}
    lesson = pick_elllo_lesson()
    with lock:
        if not lesson:
            return {"ok": False, "error": t("讀不到 ELLLO 的課程（可能是網路問題），請稍後再試"), **ctl.status()}
        try:
            ctl.earn_choose_elllo(nonce, lesson)
        except RuleError as e:
            return {"ok": False, "error": str(e), **ctl.status()}
        log.info("換時間（ELLLO）：隨機選到「%s」", lesson["title"])
        st = ctl.status()
    return {"ok": True, "episode": {"title": lesson["title"], "url": lesson["url"], "question": "",
                                    "questions": len(lesson["quiz"]), "video": bool(lesson.get("vimeo"))}, **st}


def earn_random(msg: dict) -> dict:
    """隨機挑一部 5～15 分鐘的影片（引擎自己查頻道清單與影片長度；網路查詢不佔用鎖）。"""
    nonce = msg.get("nonce", "")
    with lock:
        try:
            ctl._earn_session(nonce)
        except RuleError as e:
            return {"ok": False, "error": str(e), **ctl.status()}
        channels = [dict(c) for c in ctl.s.earn_channels]
    v = pick_random(channels, EARN_MIN_VIDEO_SECONDS, EARN_MAX_VIDEO_SECONDS)
    with lock:
        if not v:
            return {"ok": False, "error": t("找不到 5～15 分鐘的影片（可能是網路問題），請稍後再試"), **ctl.status()}
        try:
            ctl.earn_choose(nonce, v["id"], v["title"], v["length"], v["channel"])
        except RuleError as e:
            return {"ok": False, "error": str(e), **ctl.status()}
        log.info("看影片換額度：隨機選到「%s」（%s，%d 秒）", v["title"], v["channel"], v["length"])
        st = ctl.status()
    return {"ok": True, "video": v, **st}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            line = self.rfile.readline(65536)
            reply = handle(json.loads(line.decode("utf-8")))
        except Exception as e:  # 壞掉的請求不應讓引擎掛掉
            log.exception("處理請求失敗")
            reply = {"ok": False, "error": t("引擎錯誤：{e}", e=e)}
        self.wfile.write((json.dumps(reply, ensure_ascii=False) + "\n").encode("utf-8"))


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = False   # Windows 上設 True 會允許重複綁定，破壞單一實例


# ------------------------------------------------------------------ 看影片換額度的播放頁（HTTP，只限本機）
EARN_PAGE = Path(__file__).resolve().with_name("earn.html")


class EarnHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):        # 不要把每個請求都寫進 log
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj: dict, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/earn":
            self._send(200, EARN_PAGE.read_bytes(), "text/html; charset=utf-8")
        elif url.path in ("/earn/info", "/earn/bbcquiz"):
            nonce = parse_qs(url.query).get("n", [""])[0]
            with lock:
                try:
                    if url.path == "/earn/info":
                        self._json({"ok": True, **ctl.earn_info(nonce), "lang": ctl.s.lang})
                    else:
                        self._json({"ok": True, "questions": ctl.bbc_questions(nonce)})
                except RuleError as e:
                    self._json({"ok": False, "error": str(e)})
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/earn/hb", "/earn/bbcsubmit"):
            self._send(404, b"not found", "text/plain")
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            d = json.loads(self.rfile.read(min(n, 4096)).decode("utf-8"))
        except (ValueError, OSError):
            self._json({"ok": False, "error": "bad request"}, 400)
            return
        if path == "/earn/bbcsubmit":
            with lock:
                try:
                    res = ctl.bbc_submit(str(d.get("n", "")), d.get("answers", []))
                except RuleError as e:
                    self._json({"ok": False, "error": str(e)})
                    return
                log.info("換時間（聽力測驗）：%d/%d %s", res["correct"], res["total"],
                         "通過，+%d 分鐘" % res["bonus"] if res["passed"] else "沒通過")
            save_state()
            enforce(force=True)
            self._json({"ok": True, "result": res})
            return
        with lock:
            try:
                r = ctl.earn_heartbeat(str(d.get("n", "")), bool(d.get("playing")), bool(d.get("visible")),
                                       d.get("current", 0), d.get("duration", 0))
            except RuleError as e:
                self._json({"ok": False, "error": str(e)})
                return
            if r["state"] == "done":
                log.info("看影片換額度：看完了，%s +%d 分鐘", r["target"], r["bonus"])
        if r["state"] == "done":
            save_state()
            enforce(force=True)        # 馬上解除封鎖、把 YouTube 重新寫回 hosts
        self._json({"ok": True, **r})


# ------------------------------------------------------------------ 執行封鎖
_hosts_active = None   # 上次寫進 hosts 的網站清單
_enforce_lock = threading.Lock()
_kill_ips: dict[str, float] = {}   # IP -> 持續切斷到這個 monotonic 時間
_apps_active = None                 # 上次執行封鎖時的程式清單
_grace: dict[str, float] = {}      # 倒數中的程式 -> 關閉的 monotonic 時間
GRACE_SECONDS = 30                  # 正常封鎖的倒數秒數
GRACE_SECONDS_SHORT = 5             # 封鎖不到 1 分鐘時（測試用）的倒數秒數


def enforce(force: bool = False) -> None:
    with _enforce_lock:
        _enforce(force)


def _enforce(force: bool) -> None:
    global _hosts_active
    with lock:
        act = ctl.active()           # 所有鎖定中的清單 + 用完的額度
        remaining = ctl.remaining()
        sites, apps = act["sites"], act["apps"]
        locked = bool(sites or apps or act["keywords"])
        # 看影片換額度進行中：播放器需要的網域暫時不寫進 hosts（最上層的 YouTube 分頁仍由小幫手擋下）
        exclude = list(act["exceptions"]) + (EARN_HOSTS if ctl.earn_video_active() else [])
    # 新加入封鎖的網站：在寫 hosts 之前先查 IP，之後 15 秒內持續切斷通往這些 IP 的舊連線。
    # 時間不拉長，因為 CDN（如 Cloudflare）的 IP 是很多網站共用的，切太久會誤傷其他網站。
    now = time.monotonic()
    new_sites = [s for s in sites if s not in (_hosts_active or [])]
    if new_sites:
        t0 = time.monotonic()
        domains = [d for s in new_sites for d in (s, "www." + s)]   # m. 常常不存在，查了只會變慢
        for ip in blockers.resolve_ips(domains):
            _kill_ips[ip] = now + 15
        took = time.monotonic() - t0
        if took > 1.0:
            log.info("查詢網站 IP 花了 %.1f 秒（上限 1.5 秒，不影響封鎖）", took)
    for ip in [ip for ip, exp in _kill_ips.items() if exp < now or not locked]:
        del _kill_ips[ip]
    # 封鎖中每次都檢查（防止 hosts 被手動改回去）；沒封鎖時只在狀態改變時清掉
    if force or locked or sites != _hosts_active:
        try:
            if blockers.apply_hosts(hosts_path(), sites, exclude=exclude):
                log.info("hosts 已更新（%d 個網站）", len(sites))
            _hosts_active = sites
        except OSError as e:
            log.warning("無法寫入 hosts：%s", e)
        # 不使用瀏覽器 URLBlocklist 原則：Chrome 何時重新讀取原則無法控制，
        # 會造成「封鎖開始時沒擋到、結束後還擋著」。這裡只負責清掉舊版留下的原則。
        if not DEV:
            try:
                if blockers.apply_browser_policy([]):
                    log.info("已移除舊版留下的瀏覽器網址封鎖原則")
            except OSError as e:
                log.warning("無法清除瀏覽器原則：%s", e)
    if _kill_ips:
        n = blockers.kill_connections(set(_kill_ips))
        if n:
            log.info("已切斷 %d 條通往封鎖網站的既有連線", n)
    # 新加入封鎖的程式若正在執行：先跳提醒、倒數後才關閉（給時間存檔）
    global _apps_active
    new_apps = [a for a in apps if a not in (_apps_active or [])]
    if new_apps:
        grace = GRACE_SECONDS if remaining >= 60 else GRACE_SECONDS_SHORT
        running = blockers.running_blocked(new_apps)
        if running:
            for name in running:
                _grace[name] = now + grace
            names = t("、").join(sorted(running))
            text = t("封鎖已開始。以下程式將在 {grace} 秒後被關閉，請先存檔：\n\n{names}"
                     "\n\n（倒數期間這些程式可以繼續使用）", grace=grace, names=names)
            for sid in set().union(*running.values()):
                if not blockers.notify(sid, t("FocusLock 專注鎖"), text, grace):
                    log.warning("無法在工作階段 %d 顯示提醒", sid)
            log.info("倒數 %d 秒後關閉：%s", grace, names)
    _apps_active = apps
    for name in [n for n, exp in _grace.items() if exp <= now or not locked]:
        del _grace[name]
    if apps:
        killed = blockers.kill_blocked(apps, skip=set(_grace))
        if killed:
            log.info("已結束：%s", ", ".join(killed))


def ensure_task() -> None:
    """封鎖中若排程工作被刪除就用備份的 XML 重新建立。"""
    if DEV or not TASK_XML.exists():
        return
    q = subprocess.run(["schtasks", "/query", "/tn", TASK_NAME], capture_output=True,
                       creationflags=blockers.CREATE_NO_WINDOW)
    if q.returncode != 0:
        r = subprocess.run(["schtasks", "/create", "/tn", TASK_NAME, "/xml", str(TASK_XML), "/f"],
                           capture_output=True, creationflags=blockers.CREATE_NO_WINDOW)
        log.warning("排程工作遺失，重新建立：%s", "成功" if r.returncode == 0 else r.stderr)


def main() -> None:
    global ctl
    setup_logging()
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        return   # 已經有引擎在跑（排程器每分鐘都會嘗試啟動，這是正常的）
    ctl = Controller(load_state(), mono=blockers.tick_seconds)
    log.info("引擎啟動（%s），封鎖中=%s", "開發模式" if DEV else "正式", ctl.locked)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        earn_server = ThreadingHTTPServer(("127.0.0.1", EARN_PORT), EarnHandler)
        earn_server.daemon_threads = True
        threading.Thread(target=earn_server.serve_forever, daemon=True).start()
    except OSError as e:
        log.warning("看影片換額度的播放頁無法啟動：%s", e)
    save_state()

    n = 0
    while True:
        with lock:
            before_reasons = ctl.reasons()
            jump = ctl.tick()
            reasons = ctl.reasons()
            now_locked = ctl.enforcing
        if jump:
            log.warning("偵測到系統時間被調整 %+.0f 秒，已抵銷", jump)
        changed = reasons != before_reasons    # 開始 / 結束 / 番茄鐘換階段 / 額度用完…
        if changed:
            log.info("封鎖狀態：%s", "、".join(reasons) if reasons else "沒有封鎖")
        if jump or changed:
            save_state()
        enforce(force=changed or n % 2 == 0)
        if n % 30 == 0:
            save_state()
        if now_locked and n % 60 == 0:
            ensure_task()
        n += 1
        time.sleep(1)


if __name__ == "__main__":
    main()

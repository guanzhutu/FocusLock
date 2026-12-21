"""從使用時間建立推薦封鎖列表。

規則：
* 看最近 N 天（預設 7 天）有紀錄的日子，算每個網站 / 程式的「平均每天」使用時間。
* 平均每天少於 MIN_AVG_MINUTES 分鐘的不列出來。
* 全部預設「不處理」，由使用者自己決定要不要限制（使用者的選擇）；常見分心項目標 ★。
* 建議分鐘數約為目前平均的一半（四捨五入到 5 分），改成「每日額度」時預先填好。
* 瀏覽器、檔案總管、FocusLock 本身、例外網站永遠不推薦。
"""
from __future__ import annotations

from datetime import date

from focuslock import usage as U
from focuslock.catalog import NEVER_SUGGEST_APPS, all_catalog_apps, all_catalog_sites, app_label, site_label
from focuslock.core import site_matches, url_is_excepted
from focuslock.i18n import t

MIN_AVG_MINUTES = 5


def summarize(days: int = 7, folder=None, today: date | None = None) -> dict:
    out = {"days": 0, "sites": {}, "apps": {}, "names": {}}
    for d in U.last_n_days(days, today):
        day = U.load_day(d, folder)
        if day["total"] <= 0:
            continue
        out["days"] += 1
        for key in ("sites", "apps"):
            for k, v in day[key].items():
                out[key][k] = out[key].get(k, 0.0) + v
        out["names"].update(day.get("names", {}))
    return out


def suggested_minutes(avg_sec: float) -> int:
    m = int(round(avg_sec / 60 / 2 / 5) * 5)
    return max(5, min(240, m))


def _catalog_domain(host: str) -> str:
    for d in all_catalog_sites():
        if site_matches(host, d):
            return d
    return ""


def build(summary: dict, blocked_sites=(), blocked_apps=(), allowances=(), exceptions=()) -> list[dict]:
    """回傳推薦列表（平均時間由多到少）。每一項：
    kind, target, label, avg（秒/天）, total（秒）, known（是否常見分心）, status（"" / 已封鎖 / 已有額度）,
    suggest（"allowance" / "block" / "none"）, minutes（建議額度）。"""
    n = max(1, summary.get("days", 0))
    rows: list[dict] = []

    # 網站：子網域併到目錄裡的網域（m.youtube.com → youtube.com）
    grouped: dict[str, float] = {}
    for host, sec in summary.get("sites", {}).items():
        if url_is_excepted(host, exceptions):
            continue
        key = _catalog_domain(host) or (host[4:] if host.startswith("www.") else host)
        grouped[key] = grouped.get(key, 0.0) + sec
    for key, total in grouped.items():
        rows.append(_row("site", key, site_label(key), total, n, key in all_catalog_sites(),
                         blocked=any(site_matches(key, b) for b in blocked_sites),
                         allowed=any(a["kind"] == "site" and site_matches(key, a["target"]) for a in allowances)))

    names = summary.get("names", {})
    for exe, total in summary.get("apps", {}).items():
        if exe in NEVER_SUGGEST_APPS:
            continue
        label = app_label(exe) or names.get(exe, "") or exe
        rows.append(_row("app", exe, label, total, n, exe in all_catalog_apps(),
                         blocked=exe in blocked_apps,
                         allowed=any(a["kind"] == "app" and a["target"] == exe for a in allowances)))

    rows = [r for r in rows if r["avg"] >= MIN_AVG_MINUTES * 60]
    rows.sort(key=lambda r: -r["avg"])
    return rows


def status_label(status: str) -> str:
    """row["status"]（"已封鎖" / "已有額度" / ""，是比對用的固定值）的顯示文字。"""
    return t(status) if status else ""


def _row(kind, target, label, total, n, known, blocked, allowed) -> dict:
    avg = total / n
    status = "已封鎖" if blocked else ("已有額度" if allowed else "")
    # 封鎖清單和每日額度是兩份清單（2026-12-20）：blocked / allowed 分開記，已封鎖的照樣可以設額度
    return {"kind": kind, "target": target, "label": label or target, "avg": avg, "total": total,
            "known": known, "status": status, "blocked": bool(blocked), "allowed": bool(allowed),
            "suggest": "none",                 # 全部預設不處理，使用者自己挑
            "minutes": suggested_minutes(avg)}

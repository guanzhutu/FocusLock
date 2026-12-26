"""封鎖狀態、計時與重置券的規則（不碰系統，方便測試）。

資料結構：
* 多組「封鎖清單」lists：每組有網站 sites、程式 apps、網址關鍵字 keywords。
* 一份清單在下列任一情況下算「鎖定中」：倒數 timers、番茄鐘專注時段 pomodoro、定時 schedules。
* 每日額度 allowances：某個網站 / 程式每天最多用幾分鐘，用完就封鎖到午夜。
  使用量由桌面小幫手回報「增量」，引擎用自己的有效時間累加，所以調時鐘不會重置額度。
* 額度模式（每個方案各自選）：各自額度（每個項目自己的分鐘數）或共用總額度（另一份網站 / 程式清單共用一份時間）。
  兩套設定分開存，切換模式下次重置才生效。

防作弊重點：
* 計時用「有效時間」= 系統時間 - clock_offset。引擎執行中若偵測到系統時間被
  手動調整（與開機計時器差超過 CLOCK_JUMP_TOLERANCE），就把差值加進 offset。
* 有效時間永遠不會倒退（不會小於 last_seen）。
* 鎖定中的清單只能新增，不能刪除；封鎖時間只能延長，不能縮短。
* 額度：收緊立即生效，放寬（加分鐘、刪除）隔天才生效。
"""
from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from datetime import time as dtime

from focuslock import i18n
from focuslock.i18n import t

TOKENS_PER_WEEK = 3                   # 每週重置券張數（每週一補充）
ALLOWANCE_TOKENS_PER_WEEK = 3         # 每週額度重置券張數（每週一補充；用完只能學習換時間）
UNLOCK_TOKENS_PER_WEEK = 3            # 每週解鎖券張數：取消 / 改時間「特定日期的預定封鎖」才要用
MAX_BLOCK_MINUTES = 30 * 24 * 60      # 單次最長 30 天
MIN_BLOCK_SECONDS = 10                # 最短 10 秒（方便測試）
CLOCK_JUMP_TOLERANCE = 120            # 秒；小於這個值視為正常校時
DEFAULT_LIST = "default"
DEFAULT_EARN_CHANNELS = [{"id": "UCsXVk37bltHxD1rDPwtNM8Q", "name": "Kurzgesagt – In a Nutshell"},
                         {"id": "UCsooa4yRKGN_zEE8iknghZA", "name": "TED-Ed"}]
EARN_MIN_VIDEO_SECONDS = 300          # 隨機挑選的影片長度：5～15 分鐘
EARN_MAX_VIDEO_SECONDS = 900
LESSON_METHODS = ("bbc", "elllo")     # 「聽完一課 + 這一課的測驗」的方式
EARN_BONUS_BY_METHOD = {"elllo": 15}  # ELLLO 一課只有 2～3 分鐘 → 加 15 分鐘；其他用 earn_bonus_minutes（30）
EARN_MIN_SECONDS = {"bbc": 240, "elllo": 45}   # 媒體太短就不算（影片用 EARN_MIN_VIDEO_SECONDS）
EARN_WATCH_RATIO = 0.9                # 實際觀看時間要達到影片長度的 90%
EARN_PICK_SECONDS = 600               # 打開換額度視窗後，10 分鐘內要選好影片
EARN_WATCH_SECONDS = 3 * 3600         # 一次觀看最長 3 小時（逾時作廢）
EARN_MAX_STEP = 7.0                   # 兩次回報間隔最多算 7 秒（播放頁每 5 秒回報一次）
QUIZ_QUESTIONS = 10                   # 英文測驗：題數
QUIZ_PASS = 8                         # 答對幾題算通過
QUIZ_MIN_SECONDS = 3 * QUIZ_QUESTIONS  # 平均每題至少 3 秒，太快當作亂猜
QUIZ_COOLDOWN = 600                   # 沒通過要等 10 分鐘才能再考
QUIZ_EXPIRE = 1800                    # 一份測驗 30 分鐘內要交

# 封鎖這些會讓 Windows 或本程式本身掛掉，一律忽略
PROTECTED_APPS = {
    "system", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "services.exe", "lsass.exe", "svchost.exe", "dwm.exe", "fontdrvhost.exe",
    "python.exe", "pythonw.exe", "py.exe", "pyw.exe", "conhost.exe",
    "taskhostw.exe", "sihost.exe", "ctfmon.exe", "registry",
}


class RuleError(Exception):
    """違反規則的操作（訊息會直接顯示給使用者）。"""


# ---------------------------------------------------------------- 正規化
def normalize_site(raw: str) -> str:
    s = raw.strip().lower()
    if not s or s.startswith("#"):
        return ""
    if "://" in s:
        s = s.split("://", 1)[1]
    s = s.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0]
    if s.startswith("www."):
        s = s[4:]
    s = s.strip(".")
    if "." not in s or " " in s:
        return ""
    return s


def normalize_app(raw: str) -> str:
    s = raw.strip().strip('"').lower()
    if not s or s.startswith("#"):
        return ""
    s = s.replace("/", "\\").rsplit("\\", 1)[-1]   # 允許貼上完整路徑
    if not s.endswith(".exe"):
        s += ".exe"
    return s


def normalize_keyword(raw: str) -> str:
    """網址關鍵字：'youtube.com/shorts'（網站+路徑）或 'shorts'（網址含這個字就擋）。"""
    s = raw.strip().lower()
    if not s or s.startswith("#"):
        return ""
    if "://" in s:
        s = s.split("://", 1)[1]
    if s.startswith("www."):
        s = s[4:]
    return s.rstrip("/") if "/" in s else s


def clean_list(items, fn) -> list[str]:
    out: list[str] = []
    for it in items:
        v = fn(str(it))
        if v and v not in out:
            out.append(v)
    return out


def url_matches_keyword(url: str, kw: str) -> bool:
    """url 是網址列文字（可能沒有 https://）。"""
    u = url.strip().lower()
    if "://" in u:
        u = u.split("://", 1)[1]
    if u.startswith("www."):
        u = u[4:]
    head = kw.split("/", 1)[0]
    if "/" in kw and "." in head:                 # 網站 + 路徑，例如 youtube.com/shorts
        host, _, path = u.partition("/")
        host = host.split(":", 1)[0]
        kw_path = kw.split("/", 1)[1]
        return (host == head or host.endswith("." + head)) and (path == kw_path or path.startswith(kw_path + "/")
                                                                 or path.startswith(kw_path + "?")
                                                                 or path.startswith(kw_path))
    return kw in u                                # 一般關鍵字：網址含這個字就擋


def site_matches(host: str, site: str) -> bool:
    return host == site or host.endswith("." + site)


def normalize_exception(raw: str) -> str:
    """例外（永遠允許）：'music.youtube.com'（網站，含子網域）、'discord.com/developers'（網站+路徑）、
    'file://'（所有本機檔案）。"""
    s = raw.strip().lower()
    if not s or s.startswith("#"):
        return ""
    if s.startswith("file:"):
        return "file://"
    if "://" in s:
        s = s.split("://", 1)[1]
    if s.startswith("www."):
        s = s[4:]
    s = s.rstrip("/")
    if "." not in s.split("/", 1)[0] or " " in s:
        return ""
    return s


def url_is_excepted(url: str, exceptions) -> bool:
    u = url.strip().lower()
    host = u.split("://", 1)[1] if "://" in u else u
    host = host.split("/", 1)[0].split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    for e in exceptions:
        if e == "file://":
            if u.startswith("file:") or (len(u) > 2 and u[1] == ":" and u[0].isalpha()):   # file:///… 或 C:/…
                return True
        elif "/" in e:
            if url_matches_keyword(u, e):
                return True
        elif site_matches(host, e):
            return True
    return False


# ---------------------------------------------------------------- 定時封鎖
WEEKDAY_NAMES = "一二三四五六日"     # datetime.weekday()：0 = 週一（中文；顯示用 weekday_name()）
WEEKDAY_NAMES_EN = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
# 系統自動取的名稱（存檔裡是中文）；顯示時翻譯
DEFAULT_NAMES = ("預設清單", "預設", "未命名清單", "未命名方案")


def weekday_name(i: int) -> str:
    """目前語言的星期簡稱（0 = 週一）：中文「一」、英文「Mon」。"""
    return WEEKDAY_NAMES_EN[i] if i18n.LANG == "en" else WEEKDAY_NAMES[i]


def weekday_names() -> list[str]:
    return [weekday_name(i) for i in range(7)]


def join_items(items) -> str:
    """顯示用的列舉：中文用「、」，英文用「, 」。"""
    return t("、").join(items)


def display_name(name: str) -> str:
    """清單 / 方案名稱的顯示文字：系統預設的名稱（預設清單、預設…）會翻譯，使用者取的名稱照原樣。"""
    return t(name) if name in DEFAULT_NAMES else name


def parse_hm(s: str) -> tuple[int, int]:
    try:
        h, m = (int(x) for x in str(s).strip().split(":"))
    except ValueError:
        raise RuleError(t("時間格式不正確：{value}（請用 HH:MM）", value=s)) from None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise RuleError(t("時間超出範圍：{value}", value=s))
    return h, m


def normalize_schedule(d: dict) -> dict:
    """兩種：每週固定 {"days": [0..6], ...}，或某一天的預定 {"date": "YYYY-MM-DD", ...}。"""
    sh, sm = parse_hm(d.get("start", ""))
    eh, em = parse_hm(d.get("end", ""))
    if (sh, sm) == (eh, em):
        raise RuleError(t("開始和結束時間不能一樣"))
    base = {"start": f"{sh:02d}:{sm:02d}", "end": f"{eh:02d}:{em:02d}", "list": str(d.get("list") or DEFAULT_LIST)}
    if d.get("date"):
        try:
            day = datetime.strptime(str(d["date"]), "%Y-%m-%d").date()
        except ValueError:
            raise RuleError(t("日期格式不正確：{value}", value=d['date'])) from None
        return {"date": day.isoformat(), **base}
    days = sorted({int(x) for x in d.get("days", []) if 0 <= int(x) <= 6})
    if not days:
        raise RuleError(t("請至少選一天"))
    return {"days": days, **base}


_DAY_WORDS_EN = {"每天": "Every day", "平日": "Weekdays", "週末": "Weekends"}


def _day_word(zh: str) -> str:
    # 不經過 t()：「每天」這類短字在其他畫面有不同的英文（例如「每天 07:00 重置」），共用 key 會互相蓋掉
    return _DAY_WORDS_EN[zh] if i18n.LANG == "en" else zh


def describe_days(days: list[int]) -> str:
    s = set(days)
    if s == set(range(7)):
        return _day_word("每天")
    if s == {0, 1, 2, 3, 4}:
        return _day_word("平日")
    if s == {5, 6}:
        return _day_word("週末")
    return t("週{days}", days=join_items(weekday_name(d) for d in sorted(s)))


def describe_schedule(sc: dict) -> str:
    if sc["end"] <= sc["start"]:
        span = t("{start}–（隔天）{end}", start=sc["start"], end=sc["end"])
    else:
        span = f"{sc['start']}–{sc['end']}"
    if sc.get("date"):
        day = datetime.strptime(sc["date"], "%Y-%m-%d").date()
        return t("{month}/{day}（{weekday}） {span}", month=day.month, day=day.day,
                 weekday=weekday_name(day.weekday()), span=span)
    return f"{describe_days(sc['days'])} {span}"


def schedule_windows(sc: dict, ts: float) -> list[tuple[float, float]]:
    """ts 附近（昨天、今天）這個排程的封鎖時段（開始, 結束）時間戳。跨午夜的時段以開始那天為準。"""
    sh, sm = parse_hm(sc["start"])
    eh, em = parse_hm(sc["end"])
    today = datetime.fromtimestamp(ts).date()
    out = []
    for back in (1, 0):
        day = today - timedelta(days=back)
        if sc.get("date"):
            if day.isoformat() != sc["date"]:
                continue
        elif day.weekday() not in sc["days"]:
            continue
        start = datetime.combine(day, dtime(sh, sm))
        end = datetime.combine(day, dtime(eh, em))
        if end <= start:
            end += timedelta(days=1)
        out.append((start.timestamp(), end.timestamp()))
    return out


def oneoff_window(sc: dict) -> tuple[float, float]:
    """某一天的預定：(開始, 結束) 時間戳；結束早於開始代表到隔天。"""
    day = datetime.strptime(sc["date"], "%Y-%m-%d").date()
    sh, sm = parse_hm(sc["start"])
    eh, em = parse_hm(sc["end"])
    start = datetime.combine(day, dtime(sh, sm))
    end = datetime.combine(day, dtime(eh, em))
    if end <= start:
        end += timedelta(days=1)
    return start.timestamp(), end.timestamp()


def oneoff_end(sc: dict) -> float:
    return oneoff_window(sc)[1]


def week_key(ts: float) -> str:
    y, w, _ = datetime.fromtimestamp(ts).isocalendar()
    return f"{y}-W{w:02d}"


def day_key(ts: float) -> str:
    return datetime.fromtimestamp(ts).date().isoformat()


def allowance_day_key(ts: float, reset: str) -> str:
    """額度的「哪一天」：重置時間 07:00 的話，凌晨 06:59 還算前一天。"""
    h, m = parse_hm(reset)
    return (datetime.fromtimestamp(ts) - timedelta(hours=h, minutes=m)).date().isoformat()


def next_reset(ts: float, reset: str) -> float:
    """ts 之後最近一次的額度重置時間。"""
    h, m = parse_hm(reset)
    t = datetime.fromtimestamp(ts)
    cand = datetime.combine(t.date(), dtime(h, m))
    if cand <= t:
        cand += timedelta(days=1)
    return cand.timestamp()


def next_midnight(ts: float) -> float:
    d = datetime.fromtimestamp(ts).date() + timedelta(days=1)
    return datetime.combine(d, dtime(0, 0)).timestamp()


# ---------------------------------------------------------------- 每日額度
def normalize_allowance(d: dict) -> dict:
    kind = d.get("kind", "site")
    if kind not in ("site", "app"):
        raise RuleError(t("額度類型只能是網站或程式"))
    target = normalize_site(d.get("target", "")) if kind == "site" else normalize_app(d.get("target", ""))
    if not target:
        raise RuleError(t("請輸入正確的網站（例如 youtube.com）或程式（例如 discord.exe）"))
    if kind == "app" and target in PROTECTED_APPS:
        raise RuleError(t("{target} 是系統必要程式，不能設定額度", target=target))
    try:
        minutes = int(d.get("minutes", 0))
    except (TypeError, ValueError):
        raise RuleError(t("分鐘數請輸入整數")) from None
    if not 1 <= minutes <= 24 * 60:
        raise RuleError(t("每日額度需介於 1 到 1440 分鐘"))
    return {"kind": kind, "target": target, "minutes": minutes}


def describe_allowance(a: dict) -> str:
    return t("{target} 每天 {minutes} 分鐘", target=a["target"], minutes=a["minutes"])


# ---------------------------------------------------------------- 額度模式 / 共用總額度
# 每個方案同時存兩套設定，各自獨立（網站 / 程式可以不同），"mode" 決定哪一套在用：
#   "items"  各自額度：方案的 "items"，每個項目自己的分鐘數（原本的行為）
#   "shared" 共用總額度：方案的 "shared" = {"items": [{"kind","target"}], "minutes"}，
#            清單裡的網站 / 程式共用一份每天的時間，用完全部封鎖；各自額度的清單不算。
# 舊資料的 "total"（both / total_only）轉換成 mode shared、成員 = 原本的項目。
ALLOWANCE_MODES = ("items", "shared")
DEFAULT_SHARED_MINUTES = 240
TOTAL_KEY = "total|"                       # 額度券 / 換時間紀錄裡代表總額度的 key（項目是 "kind|target"）
_TOTAL_ITEM = {"kind": "total", "target": ""}


def normalize_member(d: dict) -> dict:
    """共用總額度的成員：{"kind","target"}（沒有自己的分鐘數）。"""
    a = normalize_allowance({"kind": d.get("kind", "site"), "target": d.get("target", ""), "minutes": 1})
    return {"kind": a["kind"], "target": a["target"]}


def normalize_shared(d) -> dict:
    """{"items": [{"kind","target"}], "minutes"}；沒有 → 空清單、預設 4 小時。"""
    d = d or {}
    try:
        minutes = int(d.get("minutes", DEFAULT_SHARED_MINUTES))
    except (TypeError, ValueError):
        raise RuleError(t("分鐘數請輸入整數")) from None
    if not 1 <= minutes <= 24 * 60:
        raise RuleError(t("共用總額度需介於 1 到 1440 分鐘"))
    items: list[dict] = []
    for x in d.get("items", []):
        m = normalize_member(x)
        if m not in items:
            items.append(m)
    return {"items": items, "minutes": minutes}


def normalize_mode(mode) -> str:
    mode = mode or "items"
    if mode not in ALLOWANCE_MODES:
        raise RuleError(t("額度模式不正確"))
    return mode


def migrate_profile(p: dict) -> dict:
    """舊版方案：total（both / total_only）→ mode shared，成員 = 原本的項目。補上 mode / shared。"""
    tot = p.pop("total", None)
    try:
        minutes = int((tot or {}).get("minutes", 0))
    except (TypeError, ValueError):
        minutes = 0
    if minutes > 0 and "shared" not in p:
        p["shared"] = {"items": [{"kind": a["kind"], "target": a["target"]} for a in p.get("items", [])],
                       "minutes": min(minutes, 24 * 60)}
        p.setdefault("mode", "shared")
    p.setdefault("mode", "items")
    if p["mode"] not in ALLOWANCE_MODES:
        p["mode"] = "items"
    p["shared"] = normalize_shared(p.get("shared"))
    return p


def hm(minutes: int) -> str:
    """分鐘 → 4:00。"""
    return f"{int(minutes) // 60}:{int(minutes) % 60:02d}"


def stricter_shared(cur: dict | None, tgt: dict) -> dict:
    """今天的共用總額度和方案的取比較嚴的：分鐘取少的；新增的成員立即算；拿掉的成員今天先保留（放寬下次重置才生效）。"""
    if not cur:
        return {"items": [dict(x) for x in tgt["items"]], "minutes": tgt["minutes"]}
    items = [dict(x) for x in cur["items"]]
    items += [dict(x) for x in tgt["items"] if x not in items]
    return {"items": items, "minutes": min(cur["minutes"], tgt["minutes"])}


# ---------------------------------------------------------------- 狀態
@dataclass
class State:
    lists: list[dict] = field(default_factory=list)       # [{"id","name","sites","apps","keywords"}]
    timers: dict = field(default_factory=dict)            # 清單 id -> 倒數結束（有效時間）
    pomodoro: dict | None = None                          # {"lists","start","work","break","rounds"}
    schedules: list[dict] = field(default_factory=list)   # [{"days" 或 "date","start","end","list"}]
    schedule_skip_until: float = 0.0                      # 重置券跳過的定時：結束 <= 這個值的時段不鎖
    allowances: list[dict] = field(default_factory=list)  # 「今天」實際生效的額度 [{"kind","target","minutes"}]
    allowances_next: dict | None = None                   # 舊版欄位（只用來轉換）
    allowance_mode: str = "items"                         # 「今天」實際生效的額度模式（items / shared）
    allowance_shared: dict | None = None                  # 「今天」的共用總額度 {"items": [{"kind","target"}], "minutes"}
    allowance_total: dict | None = None                   # 舊版欄位（今天的總額度 {"minutes","mode"}；只用來轉換）
    allowance_profiles: list[dict] = field(default_factory=list)  # 額度方案 [{"id","name","items","mode","shared"}]
    profile_days: list[str] = field(default_factory=list)  # 週一～週日各用哪個方案（7 個 id）
    holiday_countries: list[str] = field(default_factory=list)  # 國定假日：哪些國家（TW / US），放假日套用 holiday_as 那天的設定
    holiday_as: int = 5                                   # 國定假日套用星期幾的設定（5 = 週六、6 = 週日）
    profile_override: dict | None = None                  # 臨時切換 {"profile": id, "until": "YYYY-MM-DD"（含）}
    allowance_skip_day: str = ""                          # 重置券：這一天額度用完也不擋
    allowance_reset: str = "07:00"                        # 每日額度每天幾點重置
    allowance_reset_next: str | None = None               # 修改過的重置時間：下一次重置之後才生效
    allowance_reset_day: str = ""                         # 內部用：上次檢查時的額度日（偵測「剛重置」）
    usage: dict = field(default_factory=dict)             # {"date", "sites": {}, "apps": {}}（有效時間的日期）
    exceptions: list[str] = field(default_factory=list)   # 永遠允許（所有清單、關鍵字、額度都適用）
    # 看教學影片換額度
    earn_channels: list[dict] = field(default_factory=lambda: [dict(c) for c in DEFAULT_EARN_CHANNELS])
    earn_bonus_minutes: int = 30                          # 看完一部影片加幾分鐘
    earn_per_day: int = 2                                 # 每天最多換幾次
    earn_log: dict = field(default_factory=dict)          # {"date": 額度日, "count": 次數, "bonus": {"kind|target": 分鐘}}
    tokens_used: list[float] = field(default_factory=list)
    allowance_tokens_used: list[float] = field(default_factory=list)   # 額度重置券的使用時間
    unlock_tokens_used: list[float] = field(default_factory=list)      # 解鎖券的使用時間
    allowance_resets: dict = field(default_factory=dict)  # {"date": 額度日, "items": {"kind|target": [重置時的已用秒數, ...]}}
    clock_offset: float = 0.0
    lang: str = "zh"                                      # 介面語言（zh / en）：引擎訊息、小幫手通知跟著用
    last_seen: float = 0.0
    # ---- 舊版欄位（只用來轉換舊資料；也方便測試直接給 sites / apps）----
    sites: list[str] | None = None
    apps: list[str] | None = None
    end_time: float | None = None

    def __post_init__(self):
        if not self.lists:
            self.lists = [{"id": DEFAULT_LIST, "name": "預設清單", "sites": list(self.sites or []),
                           "apps": list(self.apps or []), "keywords": []}]
        if self.end_time:
            self.timers.setdefault(DEFAULT_LIST, self.end_time)
        self.sites = self.apps = self.end_time = None
        for lst in self.lists:
            lst.setdefault("keywords", [])
        for sc in self.schedules:
            sc.setdefault("list", DEFAULT_LIST)
        if not self.allowance_profiles:
            # 舊資料：目前的額度（含排定的放寬）變成「預設」方案，每天都用
            base = self.allowances_next["items"] if self.allowances_next else self.allowances
            self.allowance_profiles = [{"id": DEFAULT_LIST, "name": "預設", "items": [dict(a) for a in base]}]
        self.allowances_next = None
        for p in self.allowance_profiles:
            migrate_profile(p)
        # 舊版「今天」的總額度（both / total_only）→ 今天用共用總額度，成員 = 今天的額度項目
        old = self.allowance_total
        if old and int(old.get("minutes", 0) or 0) > 0 and self.allowance_shared is None:
            self.allowance_mode = "shared"
            self.allowance_shared = {"items": [{"kind": a["kind"], "target": a["target"]} for a in self.allowances],
                                     "minutes": min(int(old["minutes"]), 24 * 60)}
        self.allowance_total = None
        if self.allowance_mode not in ALLOWANCE_MODES or (self.allowance_mode == "shared" and not self.allowance_shared):
            self.allowance_mode = "items"
        ids = [p["id"] for p in self.allowance_profiles]
        if len(self.profile_days) != 7 or any(x not in ids for x in self.profile_days):
            self.profile_days = [ids[0]] * 7
        # 舊版只有 Kurzgesagt → 補上 TED-Ed
        known = {c["id"] for c in self.earn_channels}
        if known == {DEFAULT_EARN_CHANNELS[0]["id"]}:
            self.earn_channels.append(dict(DEFAULT_EARN_CHANNELS[1]))

    @classmethod
    def from_dict(cls, d: dict) -> "State":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("sites", "apps", "end_time"):
            d.pop(k, None)
        return d


class Controller:
    def __init__(self, state: State, wall=time.time, mono=time.monotonic,
                 tokens_per_week: int = TOKENS_PER_WEEK,
                 allowance_tokens_per_week: int = ALLOWANCE_TOKENS_PER_WEEK):
        self.s = state
        self.allowance_tokens_per_week = allowance_tokens_per_week
        from focuslock import i18n
        i18n.set_lang(state.lang)
        self._wall = wall
        self._mono = mono
        self.tokens_per_week = tokens_per_week
        self._last_wall = wall()
        self._last_mono = mono()
        # 開機前時鐘被調回過去 → 拉回到 last_seen，避免時間倒退
        if self._effective_raw() < self.s.last_seen:
            self.s.clock_offset = self._last_wall - self.s.last_seen
        self.s.last_seen = max(self.s.last_seen, self._effective_raw())
        if not self.s.allowance_reset_day:
            self.s.allowance_reset_day = self.today()
        self.earn: dict | None = None     # 進行中的「看影片換額度」（不存檔，引擎重開就作廢）

    # ---- 時間 ----
    def _effective_raw(self) -> float:
        return self._wall() - self.s.clock_offset

    def tick(self) -> float | None:
        """每秒呼叫一次。回傳偵測到的時鐘跳動秒數（沒有則 None）。"""
        wall, mono = self._wall(), self._mono()
        expected = self._last_wall + (mono - self._last_mono)
        drift = wall - expected
        jumped = None
        if abs(drift) > CLOCK_JUMP_TOLERANCE:
            self.s.clock_offset += drift
            jumped = drift
        self._last_wall, self._last_mono = wall, mono
        self.s.last_seen = max(self.s.last_seen, self._effective_raw())
        now = self.now()
        self.s.timers = {k: v for k, v in self.s.timers.items() if v > now}
        self.s.schedules = [sc for sc in self.s.schedules if not (sc.get("date") and oneoff_end(sc) <= now)]
        if self.s.pomodoro and self._pomodoro_phase(now) is None:
            self.s.pomodoro = None
        # 跨過重置時間 → 套用排定的變更（新的重置時間、放寬的額度）
        aday = self.today()
        if self.s.allowance_reset_day and aday != self.s.allowance_reset_day:
            if self.s.allowance_reset_next:
                self.s.allowance_reset, self.s.allowance_reset_next = self.s.allowance_reset_next, None
                aday = self.today()
                # 換成新的重置時間時重新開始計算，避免新算法把剛重置的這段時間又算回「已用完的那一天」
                self.s.usage = {"date": aday, "sites": {}, "apps": {}}
                self.s.allowance_skip_day = ""
            # 新的一天：照今天該用的方案重新設定額度（放寬的變更在這時候生效）
            pid = self.profile_for_day(aday)
            self.s.allowances = [dict(a) for a in self.profile_items(pid)]
            sh = self.profile_shared(pid)
            self.s.allowance_shared = {"items": [dict(x) for x in sh["items"]], "minutes": sh["minutes"]}
            self.s.allowance_mode = self.profile_mode(pid)
            if self.s.profile_override and aday > self.s.profile_override["until"]:
                self.s.profile_override = None
        self.s.allowance_reset_day = aday
        return jumped

    def now(self) -> float:
        return max(self._effective_raw(), self.s.last_seen)

    def today(self) -> str:
        """額度用的「今天」（依重置時間，例如 07:00 前還算前一天）。"""
        return allowance_day_key(self.now(), self.s.allowance_reset)

    def next_allowance_reset(self) -> float:
        return next_reset(self.now(), self.s.allowance_reset)

    # ---- 清單 ----
    def get_list(self, list_id: str) -> dict:
        for lst in self.s.lists:
            if lst["id"] == list_id:
                return lst
        raise RuleError(t("找不到這份清單"))

    def list_name(self, list_id: str) -> str:
        """顯示用的清單名稱（系統預設名稱會翻譯）。"""
        try:
            return display_name(self.get_list(list_id)["name"])
        except RuleError:
            return t("（已刪除的清單）")

    # ---- 番茄鐘 ----
    def _pomodoro_phase(self, now: float):
        """回傳 (是否專注中, 第幾輪(從 1 起), 這個階段結束時間)；整個番茄鐘結束則 None。"""
        p = self.s.pomodoro
        if not p:
            return None
        work, brk, rounds = p["work"], p["break"], p["rounds"]
        elapsed = now - p["start"]
        if elapsed < 0:
            return None
        cycle = work + brk
        idx = int(elapsed // cycle)
        within = elapsed - idx * cycle
        if idx >= rounds or (idx == rounds - 1 and within >= work):
            return None
        phase_start = p["start"] + idx * cycle
        if within < work:
            return True, idx + 1, phase_start + work
        return False, idx + 1, phase_start + cycle

    # ---- 鎖定判斷 ----
    def _active_windows(self, now: float):
        for sc in self.s.schedules:
            for st, en in schedule_windows(sc, now):
                if st <= now < en and en > self.s.schedule_skip_until:
                    yield sc, en

    def list_lock_end(self, list_id: str) -> float:
        """這份清單目前鎖到什麼時候（有效時間）；沒鎖則 0。"""
        now = self.now()
        end = self.s.timers.get(list_id, 0.0)
        end = end if end > now else 0.0
        for sc, en in self._active_windows(now):
            if sc["list"] == list_id:
                end = max(end, en)
        ph = self._pomodoro_phase(now)
        if ph and ph[0] and list_id in self.s.pomodoro["lists"]:
            end = max(end, ph[2])
        return end

    def locked_lists(self) -> list[str]:
        return [lst["id"] for lst in self.s.lists if self.list_lock_end(lst["id"])]

    def _usage_today(self) -> dict:
        u = self.s.usage
        if u.get("date") != self.today():
            return {"sites": {}, "apps": {}}
        return u

    def allowance_raw_used(self, a: dict) -> float:
        """今天真正用掉的秒數（使用時間統計用這個）。"""
        u = self._usage_today()
        if a["kind"] == "app":
            return u["apps"].get(a["target"], 0.0)
        return sum(v for host, v in u["sites"].items()
                   if site_matches(host, a["target"]) and not url_is_excepted(host, self.s.exceptions))

    def _resets_today(self, a: dict) -> list[float]:
        r = self.s.allowance_resets
        return list(r.get("items", {}).get(self._akey(a), [])) if r.get("date") == self.today() else []

    def allowance_used(self, a: dict) -> float:
        """算額度用的已用時間：用過額度重置券的話，從重置那一刻重新算。"""
        raw = self.allowance_raw_used(a)
        marks = self._resets_today(a)
        return max(0.0, raw - max(marks)) if marks else raw

    # ---- 共用總額度 ----
    def total_today(self) -> dict | None:
        """今天在用的共用總額度 {"items","minutes"}；今天是各自額度模式 → None。"""
        sh = self.s.allowance_shared
        return sh if self.s.allowance_mode == "shared" and sh else None

    def items_enforced(self) -> bool:
        """今天是不是各自額度模式（各項目自己的分鐘數在算）。"""
        return self.total_today() is None

    def shared_members(self) -> list[dict]:
        """今天共用總額度的成員（各自額度模式 → 空）。"""
        tot = self.total_today()
        return list(tot["items"]) if tot else []

    def total_raw_used(self) -> float:
        """今天共用總額度成員真正用掉的秒數加總（例外照樣不算）。"""
        return sum(self.allowance_raw_used(a) for a in self.shared_members())

    def total_used(self) -> float:
        raw = self.total_raw_used()
        marks = self._resets_today(_TOTAL_ITEM)
        return max(0.0, raw - max(marks)) if marks else raw

    def total_limit(self) -> float:
        tot = self.total_today()
        return (tot["minutes"] + self.earn_bonus(_TOTAL_ITEM)) * 60 if tot else 0.0

    def total_exhausted(self) -> bool:
        if not self.total_today() or self.s.allowance_skip_day == self.today():
            return False
        return self.total_used() >= self.total_limit()

    def _own_out(self, a: dict) -> bool:
        """這個項目因為自己的分鐘數用完而封鎖（各自額度模式）。"""
        return (self.items_enforced() and self.s.allowance_skip_day != self.today()
                and self.allowance_used(a) >= self.allowance_limit(a))

    def exhausted_allowances(self) -> list[dict]:
        if self.s.allowance_skip_day == self.today():
            return []
        if not self.items_enforced():
            return self.shared_members() if self.total_exhausted() else []   # 總額度用完 → 所有成員封鎖
        return [a for a in self.s.allowances if self.allowance_used(a) >= self.allowance_limit(a)]

    @staticmethod
    def _akey(a: dict) -> str:
        return f"{a['kind']}|{a['target']}"

    def earn_bonus(self, a: dict) -> int:
        log = self.s.earn_log
        return int(log.get("bonus", {}).get(self._akey(a), 0)) if log.get("date") == self.today() else 0

    def allowance_limit(self, a: dict) -> float:
        """今天實際的上限（秒）= 額度 + 看影片換到的加時。"""
        return (a["minutes"] + self.earn_bonus(a)) * 60

    @property
    def locked(self) -> bool:
        """有任何清單鎖定中（編輯規則的嚴格模式以此為準）。"""
        return bool(self.locked_lists())

    @property
    def enforcing(self) -> bool:
        return self.locked or bool(self.exhausted_allowances())

    def active(self) -> dict:
        """現在實際要封鎖的網站 / 程式 / 關鍵字（所有鎖定中的清單 + 用完的額度）。"""
        sites, apps, kws = [], [], []
        for lid in self.locked_lists():
            lst = self.get_list(lid)
            sites += [x for x in lst["sites"] if x not in sites]
            apps += [x for x in lst["apps"] if x not in apps]
            kws += [x for x in lst["keywords"] if x not in kws]
        for a in self.exhausted_allowances():
            target_list = sites if a["kind"] == "site" else apps
            if a["target"] not in target_list:
                target_list.append(a["target"])
        return {"sites": sites, "apps": apps, "keywords": kws, "exceptions": list(self.s.exceptions)}

    def remaining(self) -> float:
        now = self.now()
        end = max([self.list_lock_end(lid) for lid in self.locked_lists()] or [0.0])
        if self.exhausted_allowances():
            end = max(end, self.next_allowance_reset())
        return max(0.0, end - now)

    def next_schedule_start(self) -> float:
        """接下來 8 天內最近一個定時時段的開始時間（給介面顯示用）；沒有則 0。"""
        now = self.now()
        best = 0.0
        for back in range(0, 8):
            probe = now + back * 86400
            for sc in self.s.schedules:
                for st, en in schedule_windows(sc, probe):
                    if st > now and (not best or st < best):
                        best = st
        return best

    def tokens_left(self) -> int:
        wk = week_key(self.now())
        used = sum(1 for t in self.s.tokens_used if week_key(t) == wk)
        return max(0, self.tokens_per_week - used)

    def unlock_tokens_left(self) -> int:
        wk = week_key(self.now())
        used = sum(1 for t in self.s.unlock_tokens_used if week_key(t) == wk)
        return max(0, UNLOCK_TOKENS_PER_WEEK - used)

    def allowance_tokens_left(self) -> int:
        wk = week_key(self.now())
        used = sum(1 for t in self.s.allowance_tokens_used if week_key(t) == wk)
        return max(0, self.allowance_tokens_per_week - used)

    def reasons(self) -> list[str]:
        """給介面顯示：為什麼現在在封鎖。"""
        now = self.now()
        out = []
        for lid, end in self.s.timers.items():
            if end > now:
                out.append(t("倒數：{name}", name=self.list_name(lid)))
        ph = self._pomodoro_phase(now)
        if ph:
            names = join_items(self.list_name(x) for x in self.s.pomodoro["lists"])
            tpl = "番茄鐘第 {round}/{rounds} 輪專注中：{names}" if ph[0] else "番茄鐘第 {round}/{rounds} 輪休息中：{names}"
            out.append(t(tpl, round=ph[1], rounds=self.s.pomodoro["rounds"], names=names))
        for sc, _ in self._active_windows(now):
            out.append(t("定時 {schedule}：{name}", schedule=describe_schedule(sc), name=self.list_name(sc["list"])))
        if self.total_exhausted():
            out.append(t("共用總額度用完"))
        else:
            for a in self.exhausted_allowances():
                out.append(t("額度用完：{target}", target=a["target"]))
        return out

    def status(self) -> dict:
        now = self.now()
        wall = time.time()

        def to_wall(ts):   # 轉回系統時間時四捨五入到秒，避免 09:00 因為微秒誤差顯示成 08:59
            return round(wall + ts - now) if ts else 0

        rem = self.remaining()
        ph = self._pomodoro_phase(now)
        locked_ids = self.locked_lists()
        act = self.active()
        out = self.exhausted_allowances()
        tot = self.total_today()
        if tot:   # 共用總額度模式：列出成員（沒有自己的分鐘數 → enforced False；小幫手 / 通知 / 匣圖示都看這份）
            allow = [dict(a, minutes=0, used=self.allowance_raw_used(a), bonus=0, limit=0, resets=0,
                          exhausted=a in out, own_out=False, enforced=False) for a in tot["items"]]
        else:
            allow = [dict(a, used=self.allowance_used(a), bonus=self.earn_bonus(a),
                          limit=self.allowance_limit(a), resets=len(self._resets_today(a)),
                          exhausted=a in out, own_out=self._own_out(a), enforced=True)
                     for a in self.s.allowances]
        return {
            "locked": self.locked,
            "enforcing": self.enforcing,
            "remaining": rem,
            "end_time_wall": to_wall(now + rem) if rem else 0,
            "reasons": self.reasons(),
            "active_sites": act["sites"], "active_apps": act["apps"], "active_keywords": act["keywords"],
            "exceptions": list(self.s.exceptions),
            "lists": [dict(lst, locked=lst["id"] in locked_ids,
                           lock_end_wall=to_wall(self.list_lock_end(lst["id"]))) for lst in self.s.lists],
            "timer_lists": [lid for lid, end in self.s.timers.items() if end > now],
            "pomodoro": None if not ph else {
                "working": ph[0], "round": ph[1], "rounds": self.s.pomodoro["rounds"],
                "phase_end_wall": to_wall(ph[2]), "lists": list(self.s.pomodoro["lists"]),
                "work": self.s.pomodoro["work"], "break": self.s.pomodoro["break"]},
            "schedules": [dict(sc) for sc in self.s.schedules],
            "active_schedules": [describe_schedule(sc) for sc, _ in self._active_windows(now)],
            "next_schedule_wall": to_wall(self.next_schedule_start()),
            # 今天在用的額度：各自額度 → 每個項目（exhausted 現在被封鎖、own_out 可以用額度券）；
            # 共用總額度 → 成員（enforced False）
            "allowances": allow,
            "allowance_mode": self.s.allowance_mode if tot else "items",
            "allowance_items": [dict(a) for a in self.s.allowances],   # 今天的各自額度設定（不管模式）
            "allowance_total": None if not tot else {
                "minutes": tot["minutes"], "items": [dict(x) for x in tot["items"]], "used": self.total_used(),
                "bonus": self.earn_bonus(_TOTAL_ITEM), "limit": self.total_limit(),
                "resets": len(self._resets_today(_TOTAL_ITEM)), "exhausted": self.total_exhausted()},
            "earn": self.earn_status(),
            "allowances_next": self.pending_allowances(),
            "allowance_profiles": [dict(p) for p in self.s.allowance_profiles],
            "profile_days": list(self.s.profile_days),
            "profile_override": self.s.profile_override,
            "holiday_countries": list(self.s.holiday_countries),
            "holiday_as": self.s.holiday_as,
            "today_holiday": self.holiday(self.today()),
            "tomorrow_holiday": self.holiday(self._tomorrow()),
            "active_profile": self.profile_for_day(self.today()),
            "tomorrow_profile": self.profile_for_day(self._tomorrow()),
            "allowance_day": self.today(),
            "allowance_reset": self.s.allowance_reset,
            "allowance_reset_next": self.s.allowance_reset_next,
            "next_reset_wall": to_wall(self.next_allowance_reset()),
            "tokens_left": self.tokens_left(),
            "tokens_per_week": self.tokens_per_week,
            "lang": self.s.lang,
            "allowance_tokens_left": self.allowance_tokens_left(),
            "unlock_tokens_left": self.unlock_tokens_left(),
            "unlock_tokens_per_week": UNLOCK_TOKENS_PER_WEEK,
            "allowance_tokens_per_week": self.allowance_tokens_per_week,
            # 相容舊版介面 / 小幫手
            "sites": act["sites"], "apps": act["apps"],
        }

    # ---- 操作：清單 ----
    def save_list(self, list_id: str | None, name: str, sites, apps, keywords=()) -> str:
        name = (name or "").strip()[:30] or "未命名清單"
        new = {"sites": clean_list(sites, normalize_site),
               "apps": [a for a in clean_list(apps, normalize_app) if a not in PROTECTED_APPS],
               "keywords": clean_list(keywords, normalize_keyword)}
        if list_id is None:
            lid = uuid.uuid4().hex[:8]
            self.s.lists.append({"id": lid, "name": name, **new})
            return lid
        lst = self.get_list(list_id)
        if self.list_lock_end(list_id):
            removed = [x for k in ("sites", "apps", "keywords") for x in lst[k] if x not in new[k]]
            if removed:
                raise RuleError(t("「{name}」鎖定中，只能新增，不能移除：{items}",
                                  name=display_name(lst["name"]), items=join_items(removed)))
        lst.update(name=name, **new)
        return list_id

    def set_lists(self, sites, apps, keywords=None, list_id: str = DEFAULT_LIST) -> None:
        """舊版介面用：只改預設清單。"""
        lst = self.get_list(list_id)
        self.save_list(list_id, lst["name"], sites, apps, lst["keywords"] if keywords is None else keywords)

    def delete_list(self, list_id: str) -> None:
        if len(self.s.lists) <= 1:
            raise RuleError(t("至少要保留一份清單"))
        lst = self.get_list(list_id)
        if self.list_lock_end(list_id):
            raise RuleError(t("「{name}」鎖定中，不能刪除", name=display_name(lst["name"])))
        if self.s.pomodoro and list_id in self.s.pomodoro["lists"]:
            raise RuleError(t("「{name}」正在番茄鐘中，不能刪除", name=display_name(lst["name"])))
        self.s.lists.remove(lst)
        self.s.schedules = [sc for sc in self.s.schedules if sc["list"] != list_id]
        self.s.timers.pop(list_id, None)

    def _check_lists(self, list_ids) -> list[str]:
        ids = [lid for lid in dict.fromkeys(list_ids or [DEFAULT_LIST])]
        for lid in ids:
            lst = self.get_list(lid)
            if not (lst["sites"] or lst["apps"] or lst["keywords"]):
                raise RuleError(t("「{name}」是空的，請先加入要封鎖的網站、程式或關鍵字", name=display_name(lst["name"])))
        return ids

    # ---- 操作：倒數 / 封鎖到 ----
    def start(self, minutes: float = 0, seconds: float = 0, until: bool = False, lists=None) -> None:
        """倒數封鎖。until=True 代表「封鎖到 seconds 秒之後那個時間點」：
        直接把結束時間設成那個時間（只會延長、不會縮短），而不是在原本的結束時間上再加。"""
        total = float(minutes) * 60 + float(seconds)
        if not (MIN_BLOCK_SECONDS <= total <= MAX_BLOCK_MINUTES * 60):
            raise RuleError(t("封鎖時間需介於 {min} 秒到 {max} 天之間", min=MIN_BLOCK_SECONDS, max=MAX_BLOCK_MINUTES // 1440))
        ids = self._check_lists(lists)
        now = self.now()
        new_end = now + total
        if until:
            later = [lid for lid in ids if self.s.timers.get(lid, 0) >= new_end]
            if later and len(later) == len(ids):
                left = self.s.timers[later[0]] - now
                raise RuleError(t("目前的封鎖還有 {h} 小時 {m} 分，已經比你選的時間更晚結束了（封鎖只能延長，不能縮短）",
                                  h=int(left // 3600), m=int(left % 3600 // 60)))
        for lid in ids:
            cur = self.s.timers.get(lid, 0.0)
            if until or cur <= now:
                end = new_end
            else:   # 倒數中再按開始 = 延長，從原本的結束時間往後加
                end = min(cur + total, now + MAX_BLOCK_MINUTES * 60)
            self.s.timers[lid] = max(cur, end)

    # ---- 操作：番茄鐘 ----
    def start_pomodoro(self, work_min: int, break_min: int, rounds: int, lists=None) -> None:
        try:
            work_min, break_min, rounds = int(work_min), int(break_min), int(rounds)
        except (TypeError, ValueError):
            raise RuleError(t("番茄鐘的時間和輪數請輸入整數")) from None
        if not (1 <= work_min <= 240 and 1 <= break_min <= 120 and 1 <= rounds <= 12):
            raise RuleError(t("番茄鐘：專注 1–240 分、休息 1–120 分、1–12 輪"))
        if self.s.pomodoro and self._pomodoro_phase(self.now()):
            raise RuleError(t("已經有一個番茄鐘在進行中"))
        ids = self._check_lists(lists)
        self.s.pomodoro = {"lists": ids, "start": self.now(), "work": work_min * 60,
                           "break": break_min * 60, "rounds": rounds}

    # ---- 操作：定時 ----
    def set_schedules(self, schedules) -> None:
        new = [normalize_schedule(sc) for sc in schedules]
        uniq: list[dict] = []
        for sc in new:
            if sc not in uniq:
                uniq.append(sc)
        for sc in uniq:
            self.get_list(sc["list"])          # 清單要存在
        reserved = [sc for sc in self.s.schedules if sc not in uniq and sc.get("date") and oneoff_end(sc) > self.now()]
        if reserved:
            raise RuleError(t("預定封鎖要用解鎖券才能取消或改時間：{items}",
                               items=join_items(describe_schedule(sc) for sc in reserved)))
        removed = [sc for sc in self.s.schedules if sc not in uniq and self.list_lock_end(sc["list"])]
        if removed:
            raise RuleError(t("鎖定中的清單只能新增定時，不能刪除或修改：{items}",
                              items=join_items(describe_schedule(sc) for sc in removed)))
        for sc in uniq:
            if sc not in self.s.schedules:
                self._check_lists([sc["list"]])
                if sc.get("date") and oneoff_end(sc) <= self.now():
                    raise RuleError(t("這個時段已經過去了：{schedule}", schedule=describe_schedule(sc)))
        self.s.schedules = uniq

    def cancel_reservation(self, sc: dict) -> dict:
        """用一張解鎖券取消一個還沒開始的預定封鎖（改時間 = 取消舊的再新增）。進行中的只能用重置券。"""
        sc = normalize_schedule(sc)
        if not sc.get("date") or sc not in self.s.schedules:
            raise RuleError(t("找不到這個預定封鎖"))
        st, en = oneoff_window(sc)
        now = self.now()
        if st <= now < en:
            raise RuleError(t("這個預定封鎖已經開始了，只能用重置券結束"))
        if self.unlock_tokens_left() <= 0:
            raise RuleError(t("本週的解鎖券用完了（下週一補充），這個預定封鎖會照計畫進行"))
        self.s.unlock_tokens_used = [t for t in self.s.unlock_tokens_used if t >= now - 60 * 86400] + [now]
        self.s.schedules = [x for x in self.s.schedules if x != sc]
        return sc

    def add_schedule(self, sc: dict) -> dict:
        """新增一個定時 / 預定（封鎖中也可以新增，屬於收緊）。"""
        sc = normalize_schedule(sc)
        if sc.get("date"):
            st, en = oneoff_window(sc)
            if en - st > 24 * 3600:
                raise RuleError(t("預定封鎖最長 24 小時"))
        if sc in self.s.schedules:
            raise RuleError(t("已經有一模一樣的時段了"))
        self.set_schedules(self.s.schedules + [sc])
        return sc

    # ---- 操作：每日額度（方案） ----
    # 規則：每天重置時，照「今天該用的方案」重新設定 s.allowances。
    # 白天任何變更（改方案內容、換方案、臨時切換）都只會「收緊」今天的額度；放寬要等下次重置。

    def get_profile(self, pid: str) -> dict:
        for p in self.s.allowance_profiles:
            if p["id"] == pid:
                return p
        raise RuleError(t("找不到這個額度方案"))

    def profile_items(self, pid: str) -> list[dict]:
        try:
            return self.get_profile(pid)["items"]
        except RuleError:
            return []

    def profile_shared(self, pid: str) -> dict:
        try:
            return normalize_shared(self.get_profile(pid).get("shared"))
        except RuleError:
            return normalize_shared(None)

    def profile_mode(self, pid: str) -> str:
        try:
            m = self.get_profile(pid).get("mode")
        except RuleError:
            return "items"
        return m if m in ALLOWANCE_MODES else "items"

    def profile_for_day(self, day: str) -> str:
        ov = self.s.profile_override
        ids = [p["id"] for p in self.s.allowance_profiles]
        if ov and day <= ov["until"] and ov["profile"] in ids:
            return ov["profile"]
        pid = self.s.profile_days[self.day_index(day)]
        return pid if pid in ids else ids[0]

    def holiday(self, day: str) -> str:
        """這天是不是設定國家的國定假日（名稱；週末不算）。"""
        from focuslock.holidays import holiday_name
        return holiday_name(day, self.s.holiday_countries) if self.s.holiday_countries else ""

    def day_index(self, day: str) -> int:
        """這天用星期幾的設定：國定假日 → holiday_as（週六 / 週日），其他照星期。"""
        return self.s.holiday_as if self.holiday(day) else date.fromisoformat(day).weekday()

    def set_holidays(self, countries, use_day: int = 5) -> None:
        """國定假日設定。今天如果因此變嚴立即生效，變鬆等下次重置（跟其他額度設定一樣）。"""
        from focuslock.holidays import COUNTRIES
        cs = [c for c in COUNTRIES if c in set(countries or [])]
        if use_day not in (5, 6):
            raise RuleError(t("國定假日只能套用週六或週日的設定"))
        self.s.holiday_countries = cs
        self.s.holiday_as = use_day
        self._tighten_today()

    def _tomorrow(self) -> str:
        return (date.fromisoformat(self.today()) + timedelta(days=1)).isoformat()

    @staticmethod
    def _clean_items(items) -> list[dict]:
        new = []
        for a in (normalize_allowance(x) for x in items):
            if all((b["kind"], b["target"]) != (a["kind"], a["target"]) for b in new):
                new.append(a)
        return new

    def _tighten_today(self) -> None:
        """今天的額度 = 目前的額度和「今天方案」取比較嚴的：共同項目取較少分鐘、新增的項目立即生效、
        方案裡拿掉的項目今天先保留（放寬隔天才生效）。"""
        pid = self.profile_for_day(self.today())
        target = self.profile_items(pid)
        cur = {(a["kind"], a["target"]): a for a in self.s.allowances}
        tgt = {(a["kind"], a["target"]): a for a in target}
        eff = [dict(a, minutes=min(a["minutes"], tgt[k]["minutes"])) if k in tgt else dict(a) for k, a in cur.items()]
        eff += [dict(a) for k, a in tgt.items() if k not in cur]
        self.s.allowances = eff
        # 共用總額度：減少分鐘、新增成員立即生效；增加分鐘、拿掉成員等下次重置
        self.s.allowance_shared = stricter_shared(self.s.allowance_shared, self.profile_shared(pid))
        # 額度模式不在白天切換：今天照舊，下次重置才換（pending_allowances 會顯示）

    def pending_allowances(self) -> dict | None:
        """明天（下次重置後）在用的額度如果和今天不同，回傳 {"from", "profile", "mode", "items", "shared"}。
        只比較「在用的那一套」（各自額度模式不管共用總額度的設定，反之亦然）。"""
        tomorrow = self._tomorrow()
        pid = self.profile_for_day(tomorrow)
        items = self.profile_items(pid)
        mode = self.profile_mode(pid)
        sh = self.profile_shared(pid)
        if mode == self.s.allowance_mode:
            if mode == "items" and sorted(map(str, items)) == sorted(map(str, self.s.allowances)):
                return None
            cur = self.s.allowance_shared or {}
            if mode == "shared" and sh["minutes"] == cur.get("minutes") \
                    and sorted(map(str, sh["items"])) == sorted(map(str, cur.get("items", []))):
                return None
        return {"from": tomorrow, "profile": pid, "mode": mode, "items": [dict(a) for a in items],
                "shared": {"items": [dict(x) for x in sh["items"]], "minutes": sh["minutes"]}}

    def set_allowances(self, items) -> dict:
        """修改「今天使用中的方案」的內容（舊版介面 / 測試用）。收緊立即生效；放寬隔天才生效。"""
        pid = self.profile_for_day(self.today())
        self.get_profile(pid)["items"] = self._clean_items(items)
        self._tighten_today()
        return {"now": self.s.allowances, "pending": self.pending_allowances()}

    def save_profile(self, pid: str | None, name: str, items, shared=..., mode=...) -> str:
        """items：各自額度的清單；shared：{"items","minutes"}（共用總額度的成員和分鐘數）；mode：items / shared。
        shared / mode 不給（...）= 維持原本的（新方案用預設：各自額度、共用總額度空清單 4 小時）。"""
        name = (name or "").strip()[:20] or "未命名方案"
        clean = self._clean_items(items)
        sh = normalize_shared(shared) if shared is not ... else ...
        md = normalize_mode(mode) if mode is not ... else ...
        if pid is None:
            pid = uuid.uuid4().hex[:8]
            self.s.allowance_profiles.append(migrate_profile({"id": pid, "name": name, "items": clean}))
        p = self.get_profile(pid)
        p.update(name=name, items=clean)
        if sh is not ...:
            p["shared"] = sh
        if md is not ...:
            p["mode"] = md
        self._tighten_today()
        return pid

    def set_profile_shared(self, pid: str, minutes=None, items=None, mode: str | None = None) -> dict:
        """修改方案的共用總額度（分鐘數 / 成員）和 / 或額度模式。規則同 save_profile。回傳方案。"""
        p = self.get_profile(pid)
        cur = normalize_shared(p.get("shared"))
        new = normalize_shared({"minutes": cur["minutes"] if minutes is None else minutes,
                                "items": cur["items"] if items is None else items})
        md = normalize_mode(mode) if mode is not None else p.get("mode", "items")
        p["shared"], p["mode"] = new, md
        self._tighten_today()
        return p

    def delete_profile(self, pid: str) -> None:
        p = self.get_profile(pid)
        if len(self.s.allowance_profiles) <= 1:
            raise RuleError(t("至少要保留一個額度方案"))
        if pid in self.s.profile_days:
            raise RuleError(t("「{name}」還被設定在平日或假日使用，請先改用別的方案", name=display_name(p["name"])))
        if self.s.profile_override and self.s.profile_override["profile"] == pid:
            raise RuleError(t("「{name}」正在臨時使用中，請先取消臨時切換", name=display_name(p["name"])))
        self.s.allowance_profiles.remove(p)

    def set_profile_days(self, days) -> None:
        """days：週一～週日各用哪個方案 id（7 個）。"""
        days = list(days)
        if len(days) != 7:
            raise RuleError(t("需要指定週一到週日的方案"))
        for pid in days:
            self.get_profile(pid)
        self.s.profile_days = days
        self._tighten_today()

    def set_profile_override(self, pid: str | None, until: str | None = None) -> None:
        """臨時切換：從今天起到 until（含）都用 pid。pid=None 取消（放寬的部分明天才生效）。"""
        if pid is None:
            self.s.profile_override = None
        else:
            self.get_profile(pid)
            try:
                until_d = date.fromisoformat(str(until))
            except ValueError:
                raise RuleError(t("結束日期格式不正確")) from None
            if until_d.isoformat() < self.today():
                raise RuleError(t("結束日期不能早於今天"))
            if until_d > date.fromisoformat(self.today()) + timedelta(days=366):
                raise RuleError(t("臨時切換最長一年"))
            self.s.profile_override = {"profile": pid, "until": until_d.isoformat()}
        self._tighten_today()

    def set_allowance_reset(self, value: str) -> str | None:
        """修改每日額度的重置時間。下一次重置（照目前的時間）之後才生效，避免調到現在之前立刻拿到新額度。
        回傳排定的新時間（和目前一樣則 None）。"""
        h, m = parse_hm(value)
        v = f"{h:02d}:{m:02d}"
        self.s.allowance_reset_next = None if v == self.s.allowance_reset else v
        return self.s.allowance_reset_next

    def add_usage(self, sites: dict, apps: dict) -> None:
        """小幫手回報的使用量增量（秒），算在引擎自己的「今天」。"""
        today = self.today()
        if self.s.usage.get("date") != today:
            self.s.usage = {"date": today, "sites": {}, "apps": {}}
        for key, inc in (("sites", sites), ("apps", apps)):
            bucket = self.s.usage[key]
            for k, v in (inc or {}).items():
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    continue
                if 0 < v <= 120:                       # 單次回報不可能超過 2 分鐘，擋掉異常值
                    bucket[str(k).lower()] = bucket.get(str(k).lower(), 0.0) + v

    # ---- 操作：看教學影片換額度 ----
    # 流程：earn_open（選要加時的額度）→ earn_choose（選影片）→ 播放頁每 5 秒 earn_heartbeat → 完成就加時。
    # 只有「正在播放 + 頁面在前景 + 有焦點」的真實時間才算；快轉不會增加觀看時間；
    # 要看滿影片長度的 90% 並播到結尾。每天有次數上限。

    def _earn_log_today(self) -> dict:
        if self.s.earn_log.get("date") != self.today():
            self.s.earn_log = {"date": self.today(), "count": 0, "bonus": {}}
        return self.s.earn_log

    def earn_left(self) -> int:
        log = self.s.earn_log
        used = log.get("count", 0) if log.get("date") == self.today() else 0
        return max(0, self.s.earn_per_day - used)

    def earn_active(self) -> bool:
        e = self.earn
        if e and self._mono() > e["expires"]:
            self.earn = e = None
        return bool(e)

    def earn_video_active(self) -> bool:
        """看影片進行中（引擎要暫時從 hosts 放行 YouTube 播放器）。英文測驗不需要。"""
        return self.earn_active() and self.earn.get("method") == "video"

    def earn_open(self, kind: str, target: str, method: str = "video") -> str:
        if method not in ("video", "quiz", "bbc", "elllo"):
            raise RuleError(t("不支援的換時間方式"))
        if method in ("quiz",) + LESSON_METHODS and self._mono() < getattr(self, "quiz_cooldown_until", 0):
            left = int((self.quiz_cooldown_until - self._mono()) // 60) + 1
            raise RuleError(t("上一次測驗沒通過，請 {n} 分鐘後再試", n=left))
        if self.earn_left() <= 0:
            raise RuleError(t("今天已經換過 {n} 次了，明天（下次重置後）再來", n=self.s.earn_per_day))
        if kind == "total":
            if not self.total_today():
                raise RuleError(t("今天的方案沒有用共用總額度"))
            target = t("共用總額度")                 # 只給畫面顯示；加時記在 TOTAL_KEY
        else:
            if not self.items_enforced():
                raise RuleError(t("今天是「共用總額度」模式，各項目的分鐘數不算；請把換到的時間加到共用總額度"))
            a = next((x for x in self.s.allowances if x["kind"] == kind and x["target"] == target), None)
            if not a:
                raise RuleError(t("今天的額度裡沒有這個項目"))
        if not self.s.earn_channels:
            raise RuleError(t("還沒有設定可以觀看的頻道"))
        self.earn = {"nonce": uuid.uuid4().hex, "kind": kind, "target": target, "method": method,
                     "bonus": EARN_BONUS_BY_METHOD.get(method, self.s.earn_bonus_minutes),
                     "video": None, "title": "",
                     "phase": "pick", "expires": self._mono() + EARN_PICK_SECONDS,
                     "watched": 0.0, "last": None, "duration": 0.0, "current": 0.0}
        return self.earn["nonce"]

    def _earn_session(self, nonce: str) -> dict:
        if not self.earn_active() or self.earn["nonce"] != nonce:
            raise RuleError(t("這次觀看已經失效，請從 FocusLock 重新開始"))
        return self.earn

    def earn_choose(self, nonce: str, video: str, title: str = "", length: float = 0, channel: str = "") -> None:
        """設定這次要看的影片（由引擎隨機挑選）。length 是從影片頁讀到的長度，比播放頁回報的更可信。"""
        e = self._earn_session(nonce)
        video = str(video).strip()
        if not (len(video) == 11 and all(ch.isalnum() or ch in "-_" for ch in video)):
            raise RuleError(t("影片代碼不正確"))
        e.update(video=video, title=str(title)[:200], channel=str(channel)[:100], length=float(length or 0),
                 phase="watch", expires=self._mono() + EARN_WATCH_SECONDS, watched=0.0, last=None)

    def earn_cancel(self, nonce: str | None = None) -> None:
        if self.earn and (nonce is None or self.earn["nonce"] == nonce):
            if self.earn.get("phase") == "quiz":       # 看過題目才放棄 = 沒通過（避免一直重抽題目）
                self.quiz_cooldown_until = self._mono() + QUIZ_COOLDOWN
            self.earn = None

    def earn_heartbeat(self, nonce: str, playing: bool, visible: bool, current: float, duration: float) -> dict:
        """播放頁的回報。回傳目前進度；看完時自動加時並結束這次觀看。"""
        e = self._earn_session(nonce)
        if e["phase"] != "watch":
            raise RuleError(t("還沒選影片"))
        now = self._mono()
        dt = 0.0 if e["last"] is None else min(max(now - e["last"], 0.0), EARN_MAX_STEP)
        e["last"] = now
        try:
            current, duration = float(current), float(duration)
        except (TypeError, ValueError):
            current, duration = 0.0, 0.0
        if duration > 0:
            # 以影片頁讀到的長度為準（播放頁回報的數字可能被改）；差太多就用比較長的那個
            e["duration"] = max(duration, e.get("length", 0)) if e.get("length") else duration
        e["current"] = current
        # 只算真實經過的時間：快轉、2 倍速都不會讓這個數字變快。
        # 影片要在最前面才算；BBC 是聽力（可以邊聽邊做別的事），只要在播放就算——聽完還要通過測驗。
        if playing and (visible or e.get("method") in LESSON_METHODS):
            e["watched"] += dt
        # 影片最少要看 5 分鐘；聽力課本身較短（ELLLO 常常 2～3 分鐘），以那一課的長度為準
        floor = 0 if e.get("method") in LESSON_METHODS else EARN_MIN_VIDEO_SECONDS
        need = max(floor, e["duration"]) * EARN_WATCH_RATIO
        out = {"state": "watching", "watched": e["watched"], "need": need, "duration": e["duration"],
               "bonus": e.get("bonus", self.s.earn_bonus_minutes), "target": e["target"]}
        if 0 < e["duration"] < EARN_MIN_SECONDS.get(e.get("method"), EARN_MIN_VIDEO_SECONDS):
            out["state"] = "too_short"
            return out
        if e["duration"] and e["watched"] >= need and current >= e["duration"] - 20:
            if e.get("method") in LESSON_METHODS:   # BBC / ELLLO：聽完之後還要通過這一課的測驗
                e.update(phase="quiz", quiz_started=now, expires=now + QUIZ_EXPIRE)
                out["state"] = "quiz"
            else:
                self._earn_grant(e)
                out["state"] = "done"
        return out

    # ---- BBC 6 Minute English：聽完一集 + 這一集的測驗 ----
    def earn_choose_bbc(self, nonce: str, ep: dict, rng=None) -> None:
        """ep 來自 earn.parse_bbc_episode。題目：重點單字（看解釋選單字）＋ 逐字稿填空，答案只留在引擎裡。"""
        import random
        from focuslock.earn import cloze_sentences
        e = self._earn_session(nonce)
        if e.get("method") != "bbc":
            raise RuleError(t("這次不是 BBC 聽力"))
        rng = rng or random.Random()
        terms = [t for t, _ in ep["vocab"]]
        if len(terms) < 4:
            raise RuleError(t("這一集的重點單字太少，請換一集"))

        def options(correct):
            opts = [correct] + rng.sample([t for t in terms if t != correct], 3)
            rng.shuffle(opts)
            return opts

        qs = []
        for term, definition in ep["vocab"]:
            o = options(term)
            qs.append({"prompt": t("哪個說法的意思是：{definition}", definition=definition), "options": o, "answer": o.index(term),
                       "word": term, "definition": definition})
        for c in cloze_sentences(ep.get("transcript", ""), ep["vocab"], rng=rng):
            o = options(c["answer"])
            qs.append({"prompt": t("節目裡的句子，空格應該填？\n「{sentence}」", sentence=c["sentence"]), "options": o,
                       "answer": o.index(c["answer"]), "word": c["answer"],
                       "definition": dict(ep["vocab"]).get(c["answer"], "")})
        rng.shuffle(qs)
        e["lesson"] = {"source": "BBC Learning English · 6 Minute English", "media": "audio", "mp3": ep["mp3"],
                       "vimeo": "", "url": ep["url"], "question": ep.get("question", ""),
                       "options": ep.get("options", []), "transcript": ep.get("transcript_lines", []),
                       "terms": terms, "pass": "80%"}
        e.update(video=None, title=ep["title"][:200], channel="BBC Learning English · 6 Minute English",
                 bbc={"mp3": ep["mp3"], "url": ep["url"], "question": ep.get("question", ""),
                      "options": ep.get("options", []), "transcript": ep.get("transcript_lines", []),
                      "terms": terms},
                 questions=qs, answers=[q["answer"] for q in qs], length=0.0,
                 phase="watch", expires=self._mono() + EARN_WATCH_SECONDS, watched=0.0, last=None)

    def earn_choose_elllo(self, nonce: str, lesson: dict) -> None:
        """lesson 來自 earn.pick_elllo_lesson：用 ELLLO 官方測驗（含標準答案）。有 Vimeo 影片就看影片，否則聽音檔。"""
        e = self._earn_session(nonce)
        if e.get("method") != "elllo":
            raise RuleError(t("這次不是 ELLLO"))
        quiz = lesson.get("quiz") or []
        if len(quiz) < 3:
            raise RuleError(t("這一課的測驗題目太少，請換一課"))
        qs = [{"prompt": q["prompt"], "options": list(q["options"]), "answer": q["answer"],
               "word": q["options"][q["answer"]], "definition": t("（{prompt}）", prompt=q["prompt"])} for q in quiz]
        e["lesson"] = {"source": "ELLLO", "media": "vimeo" if lesson.get("vimeo") else "audio",
                       "mp3": lesson.get("mp3", ""), "vimeo": lesson.get("vimeo", ""), "url": lesson["url"],
                       "question": "", "options": [], "transcript": lesson.get("transcript_lines", []),
                       "terms": lesson.get("terms", []), "pass": "80%"}
        e.update(video=None, title=lesson["title"][:200], channel="ELLLO", questions=qs,
                 answers=[q["answer"] for q in qs], length=0.0, phase="watch",
                 expires=self._mono() + EARN_WATCH_SECONDS, watched=0.0, last=None)

    def bbc_questions(self, nonce: str) -> list[dict]:     # BBC / ELLLO 共用
        e = self._earn_session(nonce)
        if e.get("method") not in LESSON_METHODS or e.get("phase") != "quiz":
            raise RuleError(t("要先把這一集聽完，才能開始測驗"))
        return [{"prompt": q["prompt"], "options": q["options"]} for q in e["questions"]]

    def bbc_submit(self, nonce: str, picks) -> dict:
        e = self._earn_session(nonce)
        if e.get("method") not in LESSON_METHODS or e.get("phase") != "quiz":
            raise RuleError(t("要先把這一集聽完，才能開始測驗"))
        return self._grade(e, picks, pass_ratio=0.8)

    def _grade(self, e: dict, picks, pass_ratio: float | None = None) -> dict:
        n = len(e["questions"])
        picks = list(picks)[:n] + [-1] * max(0, n - len(picks))
        review = []
        for q, ans, pick in zip(e["questions"], e["answers"], picks):
            try:
                pick = int(pick)
            except (TypeError, ValueError):
                pick = -1
            review.append({"prompt": q["prompt"], "options": q["options"], "answer": ans, "pick": pick,
                           "word": q["word"], "definition": q["definition"]})
        correct = sum(r["answer"] == r["pick"] for r in review)
        need = -(-int(n * pass_ratio * 100) // 100) if pass_ratio else QUIZ_PASS
        too_fast = self._mono() - e["quiz_started"] < 3 * n
        passed = correct >= need and not too_fast
        if passed:
            self._earn_grant(e)
        else:
            self.quiz_cooldown_until = self._mono() + QUIZ_COOLDOWN
            self.earn = None
        return {"passed": passed, "correct": correct, "total": n, "need": need, "too_fast": too_fast,
                "bonus": e.get("bonus", self.s.earn_bonus_minutes) if passed else 0, "target": e["target"], "review": review}

    def _earn_grant(self, e: dict) -> None:
        log = self._earn_log_today()
        k = TOTAL_KEY if e["kind"] == "total" else f"{e['kind']}|{e['target']}"
        log["bonus"][k] = log["bonus"].get(k, 0) + e.get("bonus", self.s.earn_bonus_minutes)
        log["count"] += 1
        self.earn = None

    # ---- 英文測驗 ----
    def quiz_start(self, nonce: str, rng=None) -> list[dict]:
        """出 10 題單字選擇題（一半「單字→意思」、一半「意思→單字」）。答案只留在引擎裡。"""
        import random
        from focuslock.quiz_words import WORDS
        e = self._earn_session(nonce)
        if e.get("method") != "quiz":
            raise RuleError(t("這次不是英文測驗"))
        rng = rng or random.Random()
        picked = rng.sample(WORDS, QUIZ_QUESTIONS)
        qs, answers = [], []
        for i, (word, definition) in enumerate(picked):
            others = rng.sample([w for w in WORDS if w[0] != word], 3)
            if i % 2 == 0:
                prompt, correct, opts = t("「{word}」的意思是？", word=word), definition, [definition] + [o[1] for o in others]
            else:
                prompt, correct, opts = t("哪個單字的意思是：{definition}", definition=definition), word, [word] + [o[0] for o in others]
            rng.shuffle(opts)
            qs.append({"prompt": prompt, "options": opts, "word": word, "definition": definition})
            answers.append(opts.index(correct))
        now = self._mono()
        e.update(phase="quiz", questions=qs, answers=answers, quiz_started=now, expires=now + QUIZ_EXPIRE)
        return [{"prompt": q["prompt"], "options": q["options"]} for q in qs]

    def quiz_submit(self, nonce: str, picks) -> dict:
        e = self._earn_session(nonce)
        if e.get("phase") != "quiz":
            raise RuleError(t("測驗還沒開始"))
        picks = list(picks)[:QUIZ_QUESTIONS] + [-1] * max(0, QUIZ_QUESTIONS - len(picks))
        elapsed = self._mono() - e["quiz_started"]
        review = []
        for q, ans, pick in zip(e["questions"], e["answers"], picks):
            try:
                pick = int(pick)
            except (TypeError, ValueError):
                pick = -1
            review.append({"prompt": q["prompt"], "options": q["options"], "answer": ans, "pick": pick,
                           "word": q["word"], "definition": q["definition"]})
        correct = sum(r["answer"] == r["pick"] for r in review)
        too_fast = elapsed < QUIZ_MIN_SECONDS
        passed = correct >= QUIZ_PASS and not too_fast
        if passed:
            self._earn_grant(e)
        else:
            self.quiz_cooldown_until = self._mono() + QUIZ_COOLDOWN
            self.earn = None
        return {"passed": passed, "correct": correct, "total": QUIZ_QUESTIONS, "need": QUIZ_PASS,
                "too_fast": too_fast, "bonus": e.get("bonus", self.s.earn_bonus_minutes) if passed else 0,
                "target": e["target"], "review": review}

    def earn_status(self) -> dict:
        e = self.earn if self.earn_active() else None
        return {"left": self.earn_left(), "per_day": self.s.earn_per_day, "bonus_minutes": self.s.earn_bonus_minutes,
                "channels": [dict(c) for c in self.s.earn_channels],
                "quiz_cooldown": max(0, int(getattr(self, "quiz_cooldown_until", 0) - self._mono())),
                "active": None if not e else {"phase": e["phase"], "target": e["target"], "video": e["video"],
                                              "method": e.get("method", "video"),
                                              "title": e["title"], "watched": e["watched"], "nonce": e["nonce"]}}

    def earn_info(self, nonce: str) -> dict:
        e = self._earn_session(nonce)
        return {"video": e["video"], "title": e["title"], "channel": e.get("channel", ""), "target": e["target"],
                "phase": e["phase"], "bonus": e.get("bonus", self.s.earn_bonus_minutes), "ratio": EARN_WATCH_RATIO,
                "min": EARN_MIN_VIDEO_SECONDS, "method": e.get("method", "video"), "bbc": e.get("bbc"),
                "lesson": e.get("lesson"),
                "questions": len(e.get("questions") or []) if e.get("method") in LESSON_METHODS else 0}

    # ---- 操作：例外 ----
    def set_exceptions(self, items) -> None:
        """例外是「放寬」：封鎖中只能刪除，不能新增。"""
        new = clean_list(items, normalize_exception)
        added = [e for e in new if e not in self.s.exceptions]
        if added and self.enforcing:
            raise RuleError(t("封鎖中不能新增例外（只能刪除）：{items}", items=join_items(added)))
        self.s.exceptions = new

    # ---- 操作：額度重置券 ----
    def use_allowance_token(self, kind: str, target: str) -> dict:
        """把一個已經用完的額度從頭再給一次（今天剩餘 = 整份額度＋今天換到的加時）。每週 3 張，用完只能學習換時間。
        kind="total"：共用總額度重新給一整份（從現在的總使用量重新算）。"""
        if kind == "total":
            tot = self.total_today()
            if not tot:
                raise RuleError(t("今天的方案沒有用共用總額度"))
            if self.total_used() < self.total_limit():
                raise RuleError(t("共用總額度還沒用完，用完之後才能用額度重置券"))
            self._spend_allowance_token(TOTAL_KEY, self.total_raw_used())
            return {"kind": "total", "target": t("共用總額度"), "minutes": tot["minutes"]}
        if not self.items_enforced():
            raise RuleError(t("今天是「共用總額度」模式，各項目不會因為自己的分鐘數封鎖；要解除請對共用總額度使用額度券"))
        a = next((x for x in self.s.allowances if (x["kind"], x["target"]) == (kind, target)), None)
        if not a:
            raise RuleError(t("今天的方案裡沒有這個額度"))
        if self.allowance_used(a) < self.allowance_limit(a):
            raise RuleError(t("這個額度還沒用完，用完之後才能用額度重置券"))
        self._spend_allowance_token(self._akey(a), self.allowance_raw_used(a))
        return a

    def _spend_allowance_token(self, key: str, raw_used: float) -> None:
        if self.allowance_tokens_left() <= 0:
            raise RuleError(t("本週的額度重置券用完了（下週一補充）。要再加時間，請用「換時間」學習"))
        now = self.now()
        self.s.allowance_tokens_used = [t for t in self.s.allowance_tokens_used if t >= now - 60 * 86400] + [now]
        day = self.today()
        if self.s.allowance_resets.get("date") != day:
            self.s.allowance_resets = {"date": day, "items": {}}
        self.s.allowance_resets["items"].setdefault(key, []).append(raw_used)

    # ---- 操作：重置券 ----
    def set_lang(self, lang: str) -> None:
        from focuslock import i18n
        i18n.set_lang(lang)
        self.s.lang = i18n.LANG

    def use_token(self) -> None:
        """重置券：結束倒數、番茄鐘、目前這段定時。每日額度用完不能用這個解（要用額度重置券或學習換時間）。"""
        if not self.locked:
            if self.exhausted_allowances():
                raise RuleError(t("現在只有每日額度用完。重置券不能用在額度上，請到「每日額度」用額度重置券或換時間"))
            raise RuleError(t("目前沒有在封鎖，不需要使用重置券"))
        if self.tokens_left() <= 0:
            raise RuleError(t("本週的重置券已經用完了，下週一才會補充"))
        now = self.now()
        self.s.tokens_used.append(now)
        cutoff = now - 60 * 86400
        self.s.tokens_used = [t for t in self.s.tokens_used if t >= cutoff]
        # 一張券：結束所有倒數與番茄鐘、跳過目前這一段定時、今天的額度用完也不擋
        ends = [en for _, en in self._active_windows(now)]
        if ends:
            self.s.schedule_skip_until = max(self.s.schedule_skip_until, max(ends))
        self.s.timers = {}
        self.s.pomodoro = None

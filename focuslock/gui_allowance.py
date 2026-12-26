"""FocusLock 介面的「每日額度」分頁。

* 直接勾選星期幾來編輯（預設只勾今天）：下面的列表就是這幾天的額度設定。
* 引擎底層仍是「方案」（profiles + profile_days），但畫面上看不到：勾選的日子和別天共用方案時，
  第一次儲存會自動複製一份給這幾天；勾選的日子設定不同時，儲存後合併成一份；沒人用的方案自動刪除。
  （對應邏輯在 plan_for_edit / assign_days / unused_plans，有測試。）
* 某一天要特別處理請用定時封鎖的指定日期。舊版的「臨時切換」引擎還認得：還在生效時只顯示「取消臨時切換」。
* 每天在重置時間（預設 07:00）照今天的方案重新開始；用完封鎖到下次重置。
* 收緊（新增、減少分鐘、換到更嚴的方案）立即生效；放寬要等下次重置，避免一時衝動。
* 額度模式：每個方案同時存「各自額度」（每個項目自己的分鐘數）和「共用總額度」（另一份網站 / 程式清單共用一份時間），
  列表上方的切換鈕切換顯示哪一套；「設為使用中」決定哪一套在用（今天的模式下次重置才換）。
"""
from __future__ import annotations

import time
import tkinter as tk
from datetime import date
from tkinter import messagebox, ttk

from focuslock import i18n
from focuslock.core import WEEKDAY_NAMES, describe_allowance, hm, normalize_shared
from focuslock.holidays import COUNTRIES, LAST_LUNAR_YEAR, holiday_label, upcoming
from focuslock.i18n import t
from focuslock.icons import shared
from focuslock.theme import COLORS

FONT = "Microsoft JhengHei UI"
MUTED = "#6a6f76"
WARN = "#b03000"
OK = "#2a7a2a"
EN_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def clock(sec: float) -> str:
    """倒數用：8:42、1:05:20。"""
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def mins(sec: float) -> str:
    m = int(sec // 60)
    return t("{h} 小時 {m} 分", h=m // 60, m=m % 60) if m >= 60 else t("{m} 分", m=m)


def _wd(i: int) -> str:
    return EN_WEEKDAYS[i] if i18n.LANG == "en" else WEEKDAY_NAMES[i]


def mmdd(day: str) -> str:
    d = date.fromisoformat(day)
    return t("{m}/{d}（{wd}）", m=d.month, d=d.day, wd=_wd(d.weekday()))


def _sep() -> str:
    return t("、")


# ---------------------------------------------------------------- 勾選日子 ↔ 引擎的方案
def day_label(i: int) -> str:
    """星期：中文「週六」、英文「Sat」。"""
    return t("週{d}", d=_wd(i))


def _runs(ticked) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for i in sorted(ticked):
        if out and out[-1][1] == i - 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [(a, b) for a, b in out]


def days_text(ticked) -> str:
    """顯示用：「週一～週五」「週一、週三」「每天」。"""
    if len(set(ticked)) == 7:
        return t("每天")
    parts = []
    for a, b in _runs(ticked):
        if b - a >= 2:
            parts.append(t("{a}～{b}", a=day_label(a), b=day_label(b)))
        else:
            parts += [day_label(i) for i in range(a, b + 1)]
    return _sep().join(parts)


def auto_name(ticked) -> str:
    """自動建立的方案名稱（只在引擎內部 / 紀錄檔看得到）：例如「週一～五」。"""
    parts = [WEEKDAY_NAMES[a] + ("～" + WEEKDAY_NAMES[b] if b - a >= 2 else
                                 "".join("、" + WEEKDAY_NAMES[i] for i in range(a + 1, b + 1)))
             for a, b in _runs(ticked)]
    return "週" + "、".join(parts)


def base_day(ticked, today_idx: int) -> int:
    """列表顯示哪一天的設定：勾了今天就用今天，否則用第一個勾選的日子。"""
    return today_idx if today_idx in ticked else min(ticked)


def plan_for_edit(days, ticked, today_idx: int) -> dict:
    """勾選的日子要編輯哪個方案。
    base：顯示 / 作為起點的方案；mixed：勾選的日子目前設定不同（儲存後合併）；
    copy：base 也被沒勾的日子使用 → 儲存時先複製一份新方案給勾選的日子，不影響別天。"""
    b = base_day(ticked, today_idx)
    base = days[b]
    return {"base": base, "base_day": b,
            "mixed": len({days[i] for i in ticked}) > 1,
            "copy": any(days[i] == base for i in range(7) if i not in ticked)}


def assign_days(days, ticked, pid: str) -> list[str]:
    """勾選的日子（0 = 週一）改用 pid，其他照舊。"""
    return [pid if i in ticked else d for i, d in enumerate(days)]


def unused_plans(plan_ids, days, override_pid: str | None = None) -> list[str]:
    """重新指定之後沒有任何一天在用的方案（舊版臨時切換還在用的不刪）。"""
    return [p for p in plan_ids if p not in days and p != override_pid]


# ---------------------------------------------------------------- 額度模式
# 每個方案（= 勾選的日子的設定）同時存兩套：各自額度（items）和共用總額度（shared：自己的網站 / 程式清單＋總時間），
# mode 決定哪一套在用。畫面上方的切換鈕只是「看哪一套」；「設為使用中」才會改 mode。
_MODE_EN = {"items": "per-item limits", "shared": "the shared limit"}    # 句子中間用（英文小寫、帶冠詞）
_SEG_EN = {"items": "Per item", "shared": "Shared limit"}


def mode_name(mode: str) -> str:
    """句子裡的模式名稱。不經過 t()：「各自額度」這類短字在不同地方英文寫法不同，共用 key 會互相蓋掉。"""
    mode = "shared" if mode == "shared" else "items"
    if i18n.LANG == "en":
        return _MODE_EN[mode]
    return "共用總額度" if mode == "shared" else "各自額度"


def seg_label(mode: str) -> str:
    """切換鈕上的模式名稱。"""
    mode = "shared" if mode == "shared" else "items"
    if i18n.LANG == "en":
        return _SEG_EN[mode]
    return "共用總額度" if mode == "shared" else "各自額度"


def parse_total(text: str) -> int | None:
    """共用總額度輸入框：「4:30」= 4 小時 30 分；只打數字時 24 以內當小時、超過當分鐘。不合法 → None。"""
    s = str(text).strip().replace("：", ":")
    try:
        if ":" in s:
            h, m = s.split(":", 1)
            minutes = int(h or 0) * 60 + int(m or 0)
            if not 0 <= int(m or 0) <= 59:
                return None
        else:
            v = float(s)
            minutes = int(round(v * 60)) if v <= 24 else int(v)
    except ValueError:
        return None
    return minutes if 1 <= minutes <= 24 * 60 else None


def mode_switch_when(today_mode: str, new_mode: str, active: bool, reset: str) -> str:
    """把勾選的日子改用 new_mode 什麼時候生效。active：勾選的日子包含今天（今天的模式是 today_mode）。
    今天的模式不在白天切換（避免靠切換模式多拿時間），一律下次重置才換。"""
    if not active:
        return t("勾選的日子不含今天，到那一天才生效")
    if today_mode == new_mode:
        return t("立即生效")
    return t("今天照舊用{old}，下次重置（{reset}）起改成{new}", old=mode_name(today_mode), reset=reset,
             new=mode_name(new_mode))


def today_allowance_text(st: dict) -> str:
    """標題列：今天在用的額度模式（方案在畫面上看不到了）。"""
    tot = st.get("allowance_total")
    if tot:
        return t("今天額度：共用總額度 {hm}　·　", hm=hm(tot["minutes"]))
    if st.get("allowances") or st.get("allowance_items"):
        return t("今天額度：各自額度　·　")
    return ""


class AllowancePicker(tk.Toplevel):
    """勾選常用網站 / 程式，一次加到目前編輯的方案。
    各自額度：每個項目設定分鐘數；共用總額度：只加成員（沒有自己的分鐘數）。已經在清單裡的顯示為已勾選、不能改。"""

    def __init__(self, tab: "AllowanceTab"):
        from focuslock.catalog import APP_CATEGORIES, SITE_CATEGORIES, category_label, item_label
        from focuslock.gui_picker import Scrollable
        super().__init__(tab)
        self.tab = tab
        self.shared = tab.view == "shared"
        self.title(t("勾選共用總額度的網站與程式") if self.shared else t("勾選常用網站與程式的每日額度"))
        self.geometry("680x640")
        self.transient(tab.winfo_toplevel())
        self.grab_set()
        if self.shared:
            existing = {(a["kind"], a["target"]): 0 for a in tab._members()}
            intro = t("加到「{plan}」的共用總額度：勾選的網站／程式共用一份每天的時間（不用各自設定分鐘數）。",
                      plan=tab.edit_name())
        else:
            existing = {(a["kind"], a["target"]): a["minutes"] for a in tab._current()}
            intro = t("加到「{plan}」的額度。勾選要限制的項目並設定每天最多幾分鐘。"
                      "已經有額度的項目顯示目前設定，要修改請直接點列表裡的分鐘數。", plan=tab.edit_name())
        ttk.Label(self, foreground=MUTED, wraplength=650, justify="left", text=intro).pack(anchor="w", padx=12, pady=(10, 4))
        sc = Scrollable(self)
        sc.pack(fill="both", expand=True, padx=6)
        self.rows: list[tuple[str, str, str, tk.BooleanVar, tk.StringVar]] = []
        self._keep: list = []      # 已有額度的列也要保留變數參照，否則會被回收、畫面變成空白
        for title, kind, cats in ((t("網站"), "site", SITE_CATEGORIES), (t("程式"), "app", APP_CATEGORIES)):
            ttk.Label(sc.inner, text=title, font=(FONT, 11, "bold")).pack(anchor="w", padx=8, pady=(8, 0))
            for cat, items in cats:
                box = ttk.LabelFrame(sc.inner, text=category_label(cat))
                box.pack(fill="x", padx=8, pady=3)
                for i, (target, name) in enumerate(items):
                    r, c = divmod(i, 2)
                    cell = ttk.Frame(box)
                    cell.grid(row=r, column=c, sticky="w", padx=6, pady=1)
                    box.columnconfigure(c, weight=1, uniform="c")
                    have = existing.get((kind, target))
                    var = tk.BooleanVar(value=have is not None)
                    mins_var = tk.StringVar(value=str(have or 30))
                    cb = ttk.Checkbutton(cell, text=" " + item_label(name), variable=var, width=19, compound="left",
                                         image=shared(self, 18).get(kind, target))
                    cb.pack(side="left")
                    sp = None
                    if not self.shared:
                        sp = ttk.Spinbox(cell, from_=1, to=1440, width=5, textvariable=mins_var)
                        sp.pack(side="left")
                        ttk.Label(cell, text=t("分/天")).pack(side="left", padx=(2, 0))
                    if have is not None:
                        cb.state(["disabled"])
                        if sp is not None:
                            sp.state(["disabled"])
                        self._keep += [var, mins_var]
                    else:
                        self.rows.append((kind, target, name, var, mins_var))
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=10)
        ttk.Button(bar, text=t("取消"), command=self.destroy).pack(side="right")
        ttk.Button(bar, text=t("新增勾選的項目") if self.shared else t("新增勾選的額度"),
                   command=self.apply).pack(side="right", padx=6)

    def apply(self):
        new = []
        for kind, target, name, var, mins_var in self.rows:
            if not var.get():
                continue
            if self.shared:
                new.append({"kind": kind, "target": target})
                continue
            try:
                m = int(mins_var.get())
            except ValueError:
                messagebox.showwarning(t("每日額度"), t("{name} 的分鐘數請輸入整數", name=name), parent=self)
                return
            new.append({"kind": kind, "target": target, "minutes": m})
        if not new:
            messagebox.showinfo(t("每日額度"), t("沒有勾選新的項目"), parent=self)
            return
        tab = self.tab
        if self.shared:
            summary = _sep().join(a["target"] for a in new)
            msg = t("在「{plan}」的共用總額度新增：\n\n{summary}\n\n{when}。確定嗎？", plan=tab.edit_name(),
                    summary=summary, when=tab.when_text(tighter=True, mode="shared"))
        else:
            summary = _sep().join(t("{target} {m} 分", target=a["target"], m=a["minutes"]) for a in new)
            msg = t("在「{plan}」新增：\n\n{summary}\n\n{when}。確定嗎？", plan=tab.edit_name(), summary=summary,
                    when=tab.when_text(tighter=True))
        if not messagebox.askyesno(t("確認"), msg, parent=self):
            return
        self.destroy()
        if self.shared:
            tab._send_shared(members=tab._members() + new, summary=t("新增 {n} 個項目", n=len(new)))
        else:
            tab._send(tab._current() + new, t("新增 {n} 個額度", n=len(new)))


COUNTRY_NAMES = {"TW": "台灣", "US": "美國"}


class HolidayDialog(tk.Toplevel):
    """國定假日：選國家（台灣 / 美國），放假的平日套用週六或週日的設定。"""

    def __init__(self, tab: "AllowanceTab"):
        super().__init__(tab)
        self.tab = tab
        st = tab.status
        self.title(t("國定假日"))
        self.configure(bg=COLORS["bg"])
        self.transient(tab.winfo_toplevel())
        self.grab_set()
        self.resizable(False, False)
        cur = set(st.get("holiday_countries", []))
        self.vars = {c: tk.BooleanVar(value=c in cur) for c in COUNTRIES}
        self.var_as = tk.IntVar(value=int(st.get("holiday_as", 5)))
        pad = {"padx": 16}
        ttk.Label(self, text=t("放假的平日自動套用週末的額度設定"), font=(FONT, 10, "bold")).pack(anchor="w", pady=(12, 6), **pad)
        r = ttk.Frame(self)
        r.pack(anchor="w", **pad)
        ttk.Label(r, text=t("國家：")).pack(side="left")
        for c in COUNTRIES:
            ttk.Checkbutton(r, text=t(COUNTRY_NAMES[c]), variable=self.vars[c], command=self._refresh).pack(side="left", padx=(0, 10))
        r = ttk.Frame(self)
        r.pack(anchor="w", pady=(6, 0), **pad)
        ttk.Label(r, text=t("套用：")).pack(side="left")
        for d in (5, 6):
            ttk.Radiobutton(r, text=t("{day}的設定", day=day_label(d)), value=d, variable=self.var_as).pack(side="left", padx=(0, 10))
        ttk.Label(self, text=t("接下來的放假日（週末本來就照週末的設定，不列出）："), foreground=MUTED).pack(anchor="w", pady=(10, 2), **pad)
        self.lbl_list = ttk.Label(self, text="", justify="left")
        self.lbl_list.pack(anchor="w", **pad)
        ttk.Label(self, foreground=MUTED, wraplength=380, justify="left",
                  text=t("台灣依人事總處規則：逢週六提前一天、逢週日延後一天補假，春節遇週末在春節後補假（補假不補班）。"
                         "農曆節日內建到 {year} 年。美國是聯邦假日。", year=LAST_LUNAR_YEAR)).pack(anchor="w", pady=(10, 0), **pad)
        bf = ttk.Frame(self)
        bf.pack(anchor="e", padx=16, pady=14)
        ttk.Button(bf, text=t("取消"), command=self.destroy).pack(side="right")
        ttk.Button(bf, text=t("儲存"), style="Accent.TButton", command=self.save).pack(side="right", padx=6)
        self._refresh()

    def countries(self) -> list[str]:
        return [c for c in COUNTRIES if self.vars[c].get()]

    def _refresh(self):
        cs = self.countries()
        if not cs:
            self.lbl_list.config(text=t("（沒有選國家：國定假日照平常的星期）"))
            return
        start = date.fromisoformat(self.tab.status.get("allowance_day", date.today().isoformat()))
        rows = [f"{mmdd(d.isoformat())}  {holiday_label(n)}" for d, n in upcoming(cs, start)]
        self.lbl_list.config(text="\n".join(rows) or t("（沒有）"))

    def save(self):
        cs, use = self.countries(), self.var_as.get()
        st = self.tab.status
        if cs == list(st.get("holiday_countries", [])) and use == int(st.get("holiday_as", 5)):
            self.destroy()
            return
        desc = t("、").join(t(COUNTRY_NAMES[c]) for c in cs) or t("不使用")
        msg = t("國定假日：{countries}，放假的平日套用{day}的設定。\n\n今天如果因此變嚴立即生效；變鬆要等下次重置。確定嗎？",
                countries=desc, day=day_label(use))
        if not messagebox.askyesno(t("國定假日"), msg, parent=self):
            return
        r = self.tab._call({"cmd": "set_holidays", "countries": cs, "as": use})
        if r:
            self.destroy()


class AllowanceTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.status: dict = {}
        self.ticked: set[int] = set()  # 勾選的星期（0 = 週一）；第一次拿到狀態時預設只勾今天
        self._seen_day = None          # 上次看到的「今天」：重置換日時，如果只勾著舊的今天，就跟著換到新的今天
        self._last = None
        self.view = "items"            # 列表顯示哪一套：items 各自額度 / shared 共用總額度（不改設定）
        self._view_set = False         # 第一次拿到狀態時，顯示勾選日子正在用的模式
        self.pending: dict = {}      # (kind, target) -> 新分鐘數：在列表裡直接改、按「儲存變更」才送出
        self.pending_total: int | None = None   # 共用總額度的新分鐘數（未儲存）
        self._editor = None          # 正在輸入分鐘數的 Spinbox
        self.editing = False         # 一般是「查看」：點哪天顯示哪天；按「編輯」才能勾好幾天、修改
        self._build()

    # ------------------------------------------------------------ 勾選的日子 → 方案
    def profiles(self) -> list[dict]:
        return self.status.get("allowance_profiles", [])

    def profile(self, pid):
        return next((p for p in self.profiles() if p["id"] == pid), None)

    def days(self) -> list[str]:
        return list(self.status.get("profile_days") or [])

    def today_idx(self) -> int:
        """今天用星期幾的設定：國定假日 → 套用週六 / 週日的設定，其他照星期。"""
        if self.status.get("today_holiday"):
            return int(self.status.get("holiday_as", 5))
        return date.fromisoformat(self.status.get("allowance_day", date.today().isoformat())).weekday()

    def override_active(self) -> dict | None:
        ov = self.status.get("profile_override")
        today = self.status.get("allowance_day", date.today().isoformat())
        return ov if ov and ov.get("until", "") >= today else None

    def plan_info(self) -> dict | None:
        days = self.days()
        if len(days) != 7 or not self.ticked:
            return None
        return plan_for_edit(days, self.ticked, self.today_idx())

    @property
    def edit_id(self):
        """畫面上顯示 / 編輯的方案（勾選的日子的設定）。"""
        info = self.plan_info()
        return info["base"] if info else None

    def edit_name(self) -> str:
        """給確認視窗用的名字：勾選的日子，例如「週一～週五」。"""
        return days_text(self.ticked) if self.ticked else ""

    def _current(self) -> list[dict]:
        """勾選日子的各自額度清單。"""
        p = self.profile(self.edit_id)
        return [dict(a) for a in (p["items"] if p else [])]

    def _shared_cfg(self) -> dict:
        """勾選日子的共用總額度設定 {"items","minutes"}。"""
        p = self.profile(self.edit_id) or {}
        try:
            return normalize_shared(p.get("shared"))
        except Exception:
            return normalize_shared(None)

    def _members(self) -> list[dict]:
        return [dict(x) for x in self._shared_cfg()["items"]]

    def plan_mode(self) -> str:
        """勾選的日子設定成用哪一套。"""
        return (self.profile(self.edit_id) or {}).get("mode") or "items"

    def shared_mode(self) -> bool:
        return self.plan_mode() == "shared"

    def today_mode(self) -> str:
        """今天實際在用的模式（引擎狀態；換模式要等下次重置，所以可能和方案不同）。"""
        return "shared" if self.status.get("allowance_total") else "items"

    def editing_active(self) -> bool:
        """勾選的日子包含今天（而且今天沒被舊版臨時切換蓋掉）→ 修改會影響今天、列表顯示今天的使用量。"""
        return self.today_idx() in self.ticked and not self.override_active()

    def when_text(self, tighter: bool, mode: str = "items") -> str:
        """修改 mode 那一套設定什麼時候生效。"""
        if not self.editing_active():
            if self.today_idx() in self.ticked:
                return t("今天有臨時切換，今天不受影響；勾選的日子到那一天才生效")
            return t("勾選的日子不含今天，到那一天才生效")
        if self.today_mode() != mode:
            txt = t("今天沒有用{mode}，下次用{mode}的那天才生效", mode=mode_name(mode))
        else:
            txt = t("立即生效") if tighter else t("下次重置（{reset}）後才生效（放寬）",
                                                   reset=self.status.get('allowance_reset', '07:00'))
        if len(self.ticked) > 1:
            txt += t("（其他勾選的日子到那一天才生效）")
        return txt

    def _commit(self, items=None, shared=..., mode=...) -> dict | None:
        """把勾選的日子的設定存起來。items：各自額度（None = 不變）；shared：{"items","minutes"}；mode：items / shared
        （... = 不變）。和別天共用方案 → 先複製一份新方案；設定不同的日子 → 合併到同一個方案；沒人用的方案刪掉。
        收緊立即、放寬等下次重置的規則全部由引擎處理。"""
        if (shared is not ... or mode is not ...) and "allowance_mode" not in (self.status or {}):
            # 舊版引擎看不懂共用總額度（會直接丟掉），先擋下來，不要讓人以為存好了
            messagebox.showwarning(t("共用總額度"), t("背景引擎還是舊版，看不懂共用總額度，設定會被丟掉。\n\n"
                                                    "請先執行 Install-or-Update.cmd 更新，再設定共用總額度。"), parent=self)
            return None
        info = self.plan_info()
        base = self.profile(info["base"]) if info else None
        if not base:
            return None
        if items is None:
            items = self._current()
        days = self.days()
        if info["copy"]:
            old_ids = {p["id"] for p in self.profiles()}
            r = self._call({"cmd": "save_profile", "id": None, "name": auto_name(self.ticked), "items": items,
                            "shared": self._shared_cfg() if shared is ... else shared,
                            "mode": self.plan_mode() if mode is ... else mode})
            if not r:
                return None
            pid = next((p["id"] for p in r.get("allowance_profiles", []) if p["id"] not in old_ids), None)
            if not pid:
                return None
        else:
            msg = {"cmd": "save_profile", "id": base["id"], "name": base["name"], "items": items}
            if shared is not ...:
                msg["shared"] = shared
            if mode is not ...:
                msg["mode"] = mode
            r = self._call(msg)
            if not r:
                return None
            pid = base["id"]
        new_days = assign_days(days, self.ticked, pid)
        if new_days != days:
            r = self._call({"cmd": "set_profile_days", "days": new_days}) or r
            ov = (self.status.get("profile_override") or {}).get("profile")
            for x in unused_plans([p["id"] for p in self.profiles()], self.days(), ov):
                rr = self.app.call({"cmd": "delete_profile", "id": x}, quiet=True)   # 刪不掉就留著，不影響使用
                if rr and rr.get("ok"):
                    self.update_status(rr)
                    r = rr
        return r

    # ------------------------------------------------------------ 版面
    def _build(self):
        ttk.Label(self, text=t("每日額度"), font=(FONT, 12, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
        self.lbl_today = ttk.Label(self, text="", font=(FONT, 10, "bold"), foreground=OK)
        self.lbl_today.pack(anchor="w", padx=12)
        self.lbl_sub = ttk.Label(self, text="", foreground=MUTED, wraplength=680, justify="left")
        self.lbl_sub.pack(anchor="w", padx=12)

        # 勾選要編輯的日子（預設只勾今天）；下面的列表就是這幾天的設定
        ttk.Style(self).configure("Today.TCheckbutton", font=(FONT, 9, "bold"))
        plan = ttk.LabelFrame(self, text=t("額度設定"))
        plan.pack(fill="x", padx=12, pady=(6, 4))
        r1 = ttk.Frame(plan)
        r1.pack(fill="x", padx=8, pady=(6, 0))
        self.btn_edit = ttk.Button(r1, text=t("✎ 編輯"), style="Accent.TButton", command=self.toggle_edit)
        self.btn_edit.pack(side="right", padx=(8, 0))
        # 查看：一排日子按鈕，點哪天就顯示哪天
        self.day_view = ttk.Frame(r1)
        self.day_btns = []
        for i in range(7):
            b = ttk.Button(self.day_view, style="Seg.TButton", width=-3,      # 負數 = 最小寬度，照文字長短
                           command=lambda i=i: self._set_ticked({i}))
            b.pack(side="left")
            self.day_btns.append(b)
        # 編輯：勾選要改的日子（可以一次勾好幾天）
        self.day_edit = ttk.Frame(r1)
        self.day_vars = [tk.BooleanVar(value=False) for _ in range(7)]
        self.day_cbs = []
        for i, var in enumerate(self.day_vars):
            cb = ttk.Checkbutton(self.day_edit, text=_wd(i), variable=var, command=lambda i=i: self._on_tick(i))
            cb.pack(side="left", padx=(0, 4))
            self.day_cbs.append(cb)
        for label, idx in ((t("全部"), range(7)), (t("週末"), (5, 6)), (t("平日"), range(5))):
            ttk.Button(self.day_edit, text=label, width=max(6, len(label) + 1),
                       command=lambda idx=idx: self._set_ticked(set(idx))).pack(side="right", padx=(4, 0))
        r2 = ttk.Frame(plan)
        r2.pack(fill="x", padx=8, pady=(2, 4))
        self.lbl_edit = ttk.Label(r2, text="", foreground=MUTED, wraplength=560, justify="left")
        self.lbl_edit.pack(side="left")
        self.btn_cancel_ov = ttk.Button(r2, text=t("取消臨時切換"), command=self.cancel_override)
        self.btn_holiday = ttk.Button(r2, text=t("🎌 國定假日…"), command=lambda: HolidayDialog(self))   # 編輯時才顯示
        # 舊版臨時切換還在生效時才顯示（新版不能再建立臨時切換，某一天要特別處理請用定時封鎖的指定日期）

        # 額度模式：兩個切換鈕只切換「看哪一套」；「設為使用中」才改這幾天用的模式
        r3 = ttk.Frame(plan)
        r3.pack(fill="x", padx=8, pady=(0, 6))
        self.btn_view = {}
        for mode in ("items", "shared"):
            b = ttk.Button(r3, style="Seg.TButton", command=lambda m=mode: self.set_view(m))
            b.pack(side="left")
            self.btn_view[mode] = b
        self.btn_use = ttk.Button(r3, text=t("設為使用中"), command=self.use_viewed_mode)
        self.btn_use.pack(side="left", padx=(10, 0))
        self.lbl_mode = ttk.Label(r3, text="", foreground=MUTED, wraplength=340, justify="left")
        self.lbl_mode.pack(side="left", padx=(10, 0))

        box = ttk.Frame(self)
        box.pack(fill="both", expand=True, padx=12, pady=4)
        self.tree = ttk.Treeview(box, columns=("kind", "minutes", "used", "state"), show="tree headings",
                                 height=7, selectmode="browse")
        self.tree.heading("#0", text=t("網站 / 程式"), anchor="w")      # 第一欄：圖示＋名稱
        self.tree.column("#0", width=190, anchor="w")
        self.icons = shared(self, 20)
        self.icons.subscribe(self._icons_ready)
        for col, width, anchor in (("kind", 50, "center"), ("minutes", 160, "center"),
                                   ("used", 150, "center"), ("state", 150, "center")):
            self.tree.column(col, width=width, anchor=anchor)
        self.tree.heading("kind", text=t("類型"))
        self.tree.heading("state", text=t("狀態"))
        self.tree.tag_configure("out", foreground=WARN)
        self.tree.tag_configure("idle", foreground="#8a8a8a")
        self.tree.tag_configure("changed", background=COLORS["accent_soft"], foreground=COLORS["accent"])
        self.tree.tag_configure("total", font=(FONT, 9, "bold"))
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())
        self.tree.bind("<Button-1>", self._on_click, add="+")
        self.tree.bind("<Double-1>", self._on_double)
        self.tree.bind("<Button-3>", self._on_right_click)
        self.tree.bind("<Return>", lambda e: self._open_editor(self.tree.focus()))

        row = ttk.Frame(self)
        row.pack(fill="x", padx=12)
        self.edit_tools = ttk.Frame(row)     # 只在編輯時顯示
        ttk.Button(self.edit_tools, text=t("✓ 勾選常用…"), command=lambda: AllowancePicker(self)).pack(side="left")
        ttk.Button(self.edit_tools, text=t("新增其他…"), command=self.add_dialog).pack(side="left", padx=(4, 0))
        txt_del = t("刪除")
        self.btn_del = ttk.Button(self.edit_tools, text=txt_del, width=-max(6, len(txt_del) + 1),
                                  command=self.delete_selected)
        self.btn_del.pack(side="left", padx=4)
        self.btn_save = ttk.Button(self.edit_tools, text=t("儲存變更"), style="Accent.TButton", command=self.save_pending)
        self.btn_save.pack(side="left", padx=(8, 0))
        txt_discard = t("放棄")
        self.btn_discard = ttk.Button(self.edit_tools, text=txt_discard, width=-max(6, len(txt_discard) + 1),
                                      command=self.discard_pending)
        self.btn_discard.pack(side="left", padx=4)
        self.btn_earn = ttk.Button(row, text=t("🎓 換時間…"), style="Accent.TButton", command=self.earn)
        self.btn_earn.pack(side="right")
        ttk.Button(row, text=t("★ 推薦…"), command=self.recommend).pack(side="right", padx=4)
        self.lbl_pending = ttk.Label(self, text="", foreground=MUTED, wraplength=680, justify="left")
        self.lbl_pending.pack(anchor="w", padx=12, pady=(6, 0))

        rs = ttk.Frame(self)
        rs.pack(fill="x", padx=12, pady=(6, 10))
        ttk.Label(rs, text=t("每天")).pack(side="left")
        self.var_rh, self.var_rm = tk.StringVar(value="07"), tk.StringVar(value="00")
        ttk.Spinbox(rs, from_=0, to=23, width=3, textvariable=self.var_rh, format="%02.0f", wrap=True).pack(side="left", padx=(4, 0))
        ttk.Label(rs, text=":").pack(side="left")
        ttk.Spinbox(rs, from_=0, to=59, width=3, textvariable=self.var_rm, format="%02.0f", wrap=True).pack(side="left")
        ttk.Label(rs, text=t("重置額度（用完會封鎖到這個時間）")).pack(side="left", padx=(4, 8))
        ttk.Button(rs, text=t("儲存重置時間"), command=self.save_reset).pack(side="left")
        self.lbl_reset = ttk.Label(rs, text="", foreground=MUTED)
        self.lbl_reset.pack(side="left", padx=8)
        self.btn_atoken = ttk.Button(rs, text=t("🎟 額度券"), command=self.use_allowance_token)
        self.btn_atoken.pack(side="right")
        # 下方三列固定貼在底部（放在列表之前排版），視窗比較矮時被壓縮的是列表，不會把它們擠出畫面
        for w in (row, self.lbl_pending, rs):
            w.pack_forget()
        rs.pack(side="bottom", fill="x", padx=12, pady=(6, 10), before=box)
        self.lbl_pending.pack(side="bottom", anchor="w", padx=12, pady=(6, 0), before=box)
        row.pack(side="bottom", fill="x", padx=12, before=box)
        self._update_edit_ui()
        self._update_mode_bar()
        self._update_buttons()

    # ------------------------------------------------------------ 狀態
    def update_status(self, st: dict):
        first = not self.status
        self.status = st
        today = st.get("allowance_day", date.today().isoformat())
        ti = self.today_idx()
        if not self.ticked:
            self.ticked = {ti}
            self._seen_day = today
        elif today != self._seen_day:
            # 換日了（重置）：如果只勾著舊的今天，就跟著換到新的今天。正在改分鐘時先不換。
            if not self.has_pending() and self._editor is None:
                old = date.fromisoformat(self._seen_day).weekday() if self._seen_day else None
                if self.ticked == {old}:
                    self.ticked = {ti}
                    self._view_set = False
                self._seen_day = today
                self._last = None
        if not self._view_set and self.plan_info():
            self.view = self.plan_mode()           # 顯示勾選的日子正在用的那一套
            self._view_set = True
        for i, (var, cb) in enumerate(zip(self.day_vars, self.day_cbs)):
            var.set(i in self.ticked)
            cb.config(style="Today.TCheckbutton" if i == ti else "TCheckbutton")
        info = self.plan_info()
        if self.editing:
            if st.get("today_holiday"):
                edit = t("正在編輯：{days}（今天放假，套用{today}的設定）", days=self.edit_name(), today=day_label(ti))
            else:
                edit = t("正在編輯：{days}（今天是{today}）", days=self.edit_name(), today=day_label(ti))
        else:
            edit = t("顯示：{days}。按「✎ 編輯」才能修改（可以一次勾好幾天）。", days=self.edit_name())
        if info and info["mixed"]:
            edit += "\n" + t("這幾天目前設定不同，顯示的是{day}的設定；儲存後這幾天會一樣", day=day_label(info["base_day"]))
        self.lbl_edit.config(text=edit, foreground=WARN if info and info["mixed"] else MUTED)
        if first:
            self.var_rh.set(st.get("allowance_reset", "07:00")[:2])
            self.var_rm.set(st.get("allowance_reset", "07:00")[3:])

        # 今天 / 下次重置 / 舊版臨時切換
        ov = self.override_active()
        hol = st.get("today_holiday")
        self.lbl_today.config(text=t("今天 {day}", day=mmdd(today))
                                   + (t("・國定假日：{name}（套用{day}的設定）", name=holiday_label(hol),
                                        day=day_label(int(st.get("holiday_as", 5)))) if hol else "")
                                   + (t("　（臨時切換到 {until}）", until=mmdd(ov['until'])) if ov else ""))
        nr = st.get("next_reset_wall", 0)
        self.lbl_sub.config(text=t("下次重置：{when}。新增、減少分鐘立即生效；放寬要等下次重置。",
                                   when=time.strftime('%m/%d %H:%M', time.localtime(nr)) if nr else '—'))
        if ov:
            self.btn_cancel_ov.pack(side="right")
        else:
            self.btn_cancel_ov.pack_forget()
        self._update_edit_ui()

        nxt = st.get("allowances_next")
        if nxt:
            if nxt.get("mode") == "shared":
                sh = nxt.get("shared") or {}
                desc = t("共用總額度 {hm}：{members}", hm=hm(sh.get("minutes", 0)),
                         members=_sep().join(x["target"] for x in sh.get("items", [])) or t("（沒有網站或程式）"))
            else:
                desc = _sep().join(describe_allowance(a) for a in nxt["items"]) or t("（沒有額度）")
                if self.today_mode() == "shared":
                    desc = t("各自額度：{desc}", desc=desc)
            self.lbl_pending.config(text=t("⏳ 下次重置後（{day}）的額度：{desc}", day=mmdd(nxt['from']), desc=desc))
        else:
            self.lbl_pending.config(text="")
        pr = st.get("allowance_reset_next")
        self.lbl_reset.config(text=t("⏳ 下次重置後改成 {time}", time=pr) if pr
                              else t("目前：{time}", time=st.get('allowance_reset', '07:00')))
        self._update_mode_bar()
        self._refresh_tree()
        self._update_buttons()

    def _update_mode_bar(self):
        """切換鈕：亮的是正在看的那一套；✓ 是勾選的日子正在用的模式。"""
        in_use = self.plan_mode() if self.plan_info() else None
        for mode, b in self.btn_view.items():
            label = seg_label(mode)
            b.config(text=("✓ " + label) if mode == in_use else label,
                     style="SegOn.TButton" if mode == self.view else "Seg.TButton")
        if in_use is None:
            self.btn_use.pack_forget()
            self.lbl_mode.config(text="")
            return
        if self.view != in_use and self.editing:
            self.btn_use.pack(side="left", padx=(10, 0), before=self.lbl_mode)
        else:
            self.btn_use.pack_forget()
        note, color = "", MUTED
        if self.editing_active() and self.today_mode() != in_use:
            note, color = t("⏳ 今天照舊用{old}，下次重置後改成{new}", old=mode_name(self.today_mode()),
                            new=mode_name(in_use)), WARN
        elif self.view != in_use:
            note = t("這幾天用的是{mode}（✓）；這裡只是查看", mode=mode_name(in_use))
        else:
            note = t("✓ = 這幾天使用中")
        self.lbl_mode.config(text=note, foreground=color)

    def _update_edit_ui(self):
        """查看 / 編輯：換日子的方式、編輯按鈕、下方的修改工具。"""
        ti = self.today_idx() if self.status else None
        if self.editing:
            self.day_view.pack_forget()
            self.day_edit.pack(side="left", fill="x", expand=True)
            self.btn_edit.config(text=t("完成"), style="TButton")
            self.edit_tools.pack(side="left")
            self.btn_holiday.pack(side="right", padx=(4, 0))
        else:
            self.day_edit.pack_forget()
            self.day_view.pack(side="left")
            self.btn_edit.config(text=t("✎ 編輯"), style="Accent.TButton")
            self.edit_tools.pack_forget()
            self.btn_holiday.pack_forget()
        for i, b in enumerate(self.day_btns):
            label = (t("{d}（今天・假日）", d=_wd(i)) if self.status.get("today_holiday") else t("{d}（今天）", d=_wd(i)))
            b.config(text=label if i == ti else _wd(i),
                     style="SegOn.TButton" if i in self.ticked else "Seg.TButton")

    def toggle_edit(self):
        """查看 ↔ 編輯。結束編輯時還沒儲存的修改要先確認放棄；勾了好幾天就回到其中一天（有今天就今天）。"""
        if not self.editing:
            self.editing = True
        else:
            self._close_editor(commit=True)
            if not self._confirm_drop_pending():
                return
            self.editing = False
            if len(self.ticked) > 1:
                ti = self.today_idx()
                self.ticked = {ti} if ti in self.ticked else {min(self.ticked)}
                self._view_set = False
        self._last = None
        if self.status:
            self.update_status(self.status)
        else:
            self._update_edit_ui()
            self._update_mode_bar()

    def has_pending(self) -> bool:
        return bool(self.pending) or self.pending_total is not None

    def _confirm_drop_pending(self) -> bool:
        """有還沒儲存的修改時先問要不要放棄。回傳 True = 可以繼續（沒有修改或已放棄）。"""
        if not self.has_pending():
            return True
        n = len(self.pending) + (self.pending_total is not None)
        if not messagebox.askyesno(t("每日額度"), t("「{plan}」有 {n} 項修改還沒儲存，要放棄嗎？",
                                                   plan=self.edit_name(), n=n), parent=self):
            return False
        self._close_editor(commit=False)
        self.pending = {}
        self.pending_total = None
        return True

    def set_view(self, mode: str):
        """切換列表顯示哪一套（不改任何設定）。"""
        if mode == self.view:
            return
        self._close_editor(commit=True)
        if not self._confirm_drop_pending():
            return
        self.view = mode
        self._last = None
        self._update_mode_bar()
        self._refresh_tree()
        self._update_buttons()

    def _set_ticked(self, new: set[int]) -> bool:
        """換勾選的日子。有還沒儲存的修改時先問要不要放棄。"""
        if not new:
            self.bell()                  # 至少要勾一天
            new = set(self.ticked)
        elif new != self.ticked and not self._confirm_drop_pending():
            new = set(self.ticked)
        changed = new != self.ticked
        self.ticked = new
        self._last = None
        if changed:
            self._view_set = False       # 換日子 → 顯示那幾天正在用的模式
        if self.status:
            self.update_status(self.status)
        else:
            for i, var in enumerate(self.day_vars):
                var.set(i in new)
        return changed

    def _on_tick(self, i: int):
        new = {j for j, v in enumerate(self.day_vars) if v.get()}
        self._set_ticked(new)

    def _refresh_tree(self):
        if self._editor is not None:     # 正在輸入時不要重畫（不然輸入框會跑掉）
            return
        if self.view == "shared":
            self._refresh_shared()
        else:
            self._refresh_items()

    def _refresh_items(self):
        st = self.status
        items = self._current()
        active = self.editing_active()
        in_effect = active and self.today_mode() == "items"     # 今天用各自額度 → 顯示使用量
        eff = {(a["kind"], a["target"]): a for a in st.get("allowances", [])} if in_effect else {}
        self.pending = {k: v for k, v in self.pending.items() if any((a["kind"], a["target"]) == k for a in items)}
        snap = ("items", self.editing, self.edit_id, active, in_effect, [(a["target"], a["minutes"]) for a in items],
                tuple(sorted(self.pending.items())),
                [(a["target"], a["minutes"], int(a.get("used", 0)), a.get("exhausted"), a.get("own_out"))
                 for a in eff.values()], i18n.LANG)
        if snap == self._last:
            return
        self._last = snap
        self.tree.heading("minutes", text=t("每天額度（點一下修改）") if self.editing else t("每天額度"))
        self.tree.heading("used", text=t("今天 已用 / 可用"))
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for i, a in enumerate(items):
            e = eff.get((a["kind"], a["target"]))
            kind = t("網站") if a["kind"] == "site" else t("程式")
            new = self.pending.get((a["kind"], a["target"]))
            if new is not None:
                mcell = t("{old} → {new} 分（未儲存）", old=a['minutes'], new=new)
            else:
                mcell = t("{n} 分  ✎", n=a['minutes']) if self.editing else t("{n} 分", n=a['minutes'])
            if not active:
                vals, tags = (kind, mcell, "—", (t("今天沒勾選") if self.editing else t("不是今天"))), ("idle",)
            elif not in_effect:
                vals, tags = (kind, mcell, "—", t("今天用共用總額度")), ("idle",)
            elif not e:
                vals, tags = (kind, mcell, "—", t("下次重置後生效")), ()
            else:
                used, limit = e.get("used", 0.0), e.get("limit", e["minutes"] * 60)
                extra = t("（設定 {n} 分，下次重置後）", n=a['minutes']) if e["minutes"] != a["minutes"] else ""
                if e.get("bonus"):
                    extra = t("（含換時間 +{bonus}）", bonus=e['bonus']) + extra
                if e.get("resets"):
                    extra = t("（用過額度券 ×{n}）", n=e['resets']) + extra
                if e.get("own_out", e.get("exhausted")):
                    state, tags = t("🔒 已用完・可用額度券"), ("out",)
                elif used >= limit:
                    state, tags = t("已用完（今天已用重置券）"), ()
                else:
                    # 不到 1 分鐘時顯示秒數，免得看起來像「剩 0 分卻沒封鎖」
                    state, tags = t("剩 {left}", left=clock(limit - used)), ()   # 每秒倒數，例如「剩 8:42」
                ucell = t("{used} / {limit} 分{extra}", used=mins(used), limit=int(limit // 60), extra=extra)
                vals = (kind, mcell, ucell, state)
            if new is not None:
                tags = ("changed",)
            self.tree.insert("", "end", iid=str(i), tags=tags, values=vals, text=" " + a["target"],
                             image=self.icons.get(a["kind"], a["target"]))
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel)

    def _refresh_shared(self):
        """共用總額度：第一列是總時間（點分鐘欄修改），下面是成員（沒有自己的分鐘數）。"""
        st = self.status
        cfg = self._shared_cfg()
        members = cfg["items"]
        active = self.editing_active()
        etot = st.get("allowance_total") if active else None        # 今天用共用總額度 → 顯示使用量
        eff = {(a["kind"], a["target"]): a for a in st.get("allowances", [])} if etot else {}
        snap = ("shared", self.editing, self.edit_id, active, cfg["minutes"], [(m["kind"], m["target"]) for m in members],
                self.pending_total,
                None if not etot else (etot["minutes"], int(etot.get("used", 0)), etot.get("limit"),
                                       etot.get("exhausted"), etot.get("resets"), etot.get("bonus"),
                                       tuple((x["kind"], x["target"]) for x in etot.get("items", []))),
                [(a["target"], int(a.get("used", 0)), a.get("exhausted")) for a in eff.values()], i18n.LANG)
        if snap == self._last:
            return
        self._last = snap
        self.tree.heading("minutes", text=t("每天共用（點一下修改）") if self.editing else t("每天共用"))
        self.tree.heading("used", text=t("今天 已用"))
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        # 總時間列
        if self.pending_total is not None:
            mcell = t("{old} → {new}（未儲存）", old=hm(cfg["minutes"]), new=hm(self.pending_total))
        else:
            mcell = t("{hm}  ✎", hm=hm(cfg["minutes"])) if self.editing else hm(cfg["minutes"])
        if not active:
            vals, tags = ("", mcell, "—", (t("今天沒勾選") if self.editing else t("不是今天"))), ("total", "idle")
        elif not etot:
            vals, tags = ("", mcell, "—", t("今天用各自額度")), ("total", "idle")
        else:
            used, limit = etot.get("used", 0.0), etot.get("limit", etot["minutes"] * 60)
            extra = t("（設定 {hm}，下次重置後）", hm=hm(cfg["minutes"])) if cfg["minutes"] != etot["minutes"] else ""
            if etot.get("bonus"):
                extra = t("（含換時間 +{bonus}）", bonus=etot["bonus"]) + extra
            if etot.get("resets"):
                extra = t("（用過額度券 ×{n}）", n=etot["resets"]) + extra
            if etot.get("exhausted"):
                state, tags = t("🔒 已用完・可用額度券"), ("total", "out")
            else:
                state, tags = t("剩 {left}", left=clock(limit - used)), ("total",)
            vals = ("", mcell, t("已用 {used} / {limit}{extra}", used=hm(used // 60), limit=hm(limit // 60),
                                 extra=extra), state)
        if self.pending_total is not None:
            tags = ("total", "changed")
        self.tree.insert("", "end", iid="total", tags=tags, values=vals, text=" ⏱ " + t("共用總額度"))
        # 成員
        today_members = {(x["kind"], x["target"]) for x in (etot or {}).get("items", [])}
        for i, m in enumerate(members):
            kind = t("網站") if m["kind"] == "site" else t("程式")
            e = eff.get((m["kind"], m["target"]))
            if not active:
                vals, tags = (kind, t("共用"), "—", (t("今天沒勾選") if self.editing else t("不是今天"))), ("idle",)
            elif not etot:
                vals, tags = (kind, t("共用"), "—", t("今天用各自額度")), ("idle",)
            elif (m["kind"], m["target"]) not in today_members or not e:
                vals, tags = (kind, t("共用"), "—", t("下次重置後生效")), ()
            else:
                used = e.get("used", 0.0)
                state, tags = (t("🔒 共用總額度用完"), ("out",)) if e.get("exhausted") else ("", ())
                vals = (kind, t("共用"), t("已用 {used}", used=hm(used // 60)), state)
            self.tree.insert("", "end", iid=f"m{i}", tags=tags, values=vals, text=" " + m["target"],
                             image=self.icons.get(m["kind"], m["target"]))
        # 今天還在算、但已經從設定拿掉的成員（放寬等下次重置）
        removed = [x for x in (etot or {}).get("items", []) if x not in members]
        for j, x in enumerate(removed):
            kind = t("網站") if x["kind"] == "site" else t("程式")
            e = eff.get((x["kind"], x["target"])) or {}
            self.tree.insert("", "end", iid=f"r{j}", tags=("idle",), text=" " + x["target"],
                             image=self.icons.get(x["kind"], x["target"]),
                             values=(kind, t("共用"), t("已用 {used}", used=hm(e.get("used", 0.0) // 60)),
                                     t("已移除・今天還算")))
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel)

    def _total_selected(self) -> bool:
        sel = self.tree.selection()
        return self.view == "shared" and bool(sel) and sel[0] == "total"

    def _selected(self):
        """各自額度列表裡選取的項目。"""
        if self.view != "items":
            return None
        sel = self.tree.selection()
        items = self._current()
        return items[int(sel[0])] if sel and sel[0].isdigit() and int(sel[0]) < len(items) else None

    def _selected_member(self):
        """共用總額度列表裡選取的成員。"""
        if self.view != "shared":
            return None
        sel = self.tree.selection()
        members = self._members()
        if sel and sel[0].startswith("m") and sel[0][1:].isdigit() and int(sel[0][1:]) < len(members):
            return members[int(sel[0][1:])]
        return None

    def _ticket_candidates(self) -> list[dict]:
        """現在可以用額度券的：自己用完的項目（各自額度）或用完的共用總額度（kind="total"）。"""
        st = self.status
        out = [a for a in st.get("allowances", []) if a.get("own_out", a.get("exhausted")) and a.get("enforced", True)]
        tot = st.get("allowance_total")
        if tot and tot.get("exhausted"):
            out.insert(0, dict(tot, kind="total", target=""))
        return out

    def _icons_ready(self):
        self._last = None                # 網站圖示下載好了 → 重畫列表
        self._refresh_tree()

    def _update_buttons(self):
        can_del = self._selected() is not None or self._selected_member() is not None
        self.btn_del.state(["!disabled"] if can_del else ["disabled"])
        st = self.status
        if st:
            self.btn_atoken.config(text=t("🎟 使用額度券（剩 {left}/{per}）",
                                          left=st.get('allowance_tokens_left', 0),
                                          per=st.get('allowance_tokens_per_week', 3)))
            out = self._ticket_candidates()
            self.btn_atoken.state(["!disabled"] if out else ["disabled"])
            self.btn_atoken.config(style="Accent.TButton" if out and st.get("allowance_tokens_left", 0) else "TButton")
        n = len(self.pending) + (self.pending_total is not None)
        info = self.plan_info()
        mixed = bool(info and info.get("mixed"))         # 勾的幾天設定不同：沒改東西也能「套用到這幾天」
        self.btn_save.config(text=t("儲存變更（{n}）", n=n) if n else (t("套用到這幾天") if mixed else t("儲存變更")))
        self.btn_save.state(["!disabled"] if (n or mixed) else ["disabled"])
        self.btn_discard.state(["!disabled"] if n else ["disabled"])

    # ------------------------------------------------------------ 直接在列表裡改分鐘
    def _on_click(self, ev):
        iid = self.tree.identify_row(ev.y)
        if not self.editing or not iid or self.tree.identify_region(ev.x, ev.y) != "cell":
            return
        if self.tree.column(self.tree.identify_column(ev.x), "id") != "minutes":
            return
        if iid == "total" or (self.view == "items" and iid.isdigit()):
            self.after_idle(lambda: self._open_editor(iid))

    def _on_right_click(self, ev):
        iid = self.tree.identify_row(ev.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        m = tk.Menu(self, tearoff=0)
        left = self.status.get("allowance_tokens_left", 0)
        if self.view == "shared":
            etot = self.status.get("allowance_total") if self.editing_active() else None
            if etot and etot.get("exhausted"):
                m.add_command(label=t("🎟 用額度券重置「{target}」（本週剩 {left} 張）", target=t("共用總額度"), left=left),
                              command=self.use_allowance_token)
            else:
                m.add_command(label=t("🎟 用額度券（這個額度還沒用完）"), state="disabled")
            m.add_command(label=t("🎓 換時間…"), command=self.earn)
            if self.editing:
                m.add_separator()
                m.add_command(label=t("修改共用總額度"), command=lambda: self._open_editor("total"))
                if iid.startswith("m"):
                    m.add_command(label=t("刪除"), command=self.delete_selected)
        else:
            a = self._selected()
            e = next((x for x in self.status.get("allowances", [])
                      if a and x.get("enforced", True) and (x["kind"], x["target"]) == (a["kind"], a["target"])),
                     None) if self.editing_active() else None
            if e and e.get("own_out", e.get("exhausted")):
                m.add_command(label=t("🎟 用額度券重置「{target}」（本週剩 {left} 張）", target=a['target'], left=left),
                              command=self.use_allowance_token)
            else:
                m.add_command(label=t("🎟 用額度券（這個額度還沒用完）"), state="disabled")
            m.add_command(label=t("🎓 換時間…"), command=self.earn)
            if self.editing:
                m.add_separator()
                m.add_command(label=t("修改分鐘"), command=lambda: self._open_editor(iid))
                m.add_command(label=t("刪除"), command=self.delete_selected)
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()

    def _on_double(self, ev):
        iid = self.tree.identify_row(ev.y)
        if self.editing and iid == "total" or (self.view == "items" and iid and iid.isdigit()):
            self._open_editor(iid)

    def _open_editor(self, iid):
        if not self.editing or not iid or self._editor is not None:
            return
        if iid == "total":
            if self.view != "shared":
                return
            cfg = self._shared_cfg()
            old = cfg["minutes"]
            cur = self.pending_total if self.pending_total is not None else old
            key = "total"
            spin = {"values": [hm(m) for m in range(15, 24 * 60 + 1, 15)]}
            start = hm(cur)
        else:
            if self.view != "items" or not iid.isdigit():
                return
            items = self._current()
            a = items[int(iid)] if int(iid) < len(items) else None
            if not a:
                return
            key = (a["kind"], a["target"])
            old = a["minutes"]
            spin = {"from_": 1, "to": 1440, "increment": 5}
            start = str(self.pending.get(key, a["minutes"]))
        self.tree.selection_set(iid)
        self.tree.see(iid)
        self.update_idletasks()
        box = self.tree.bbox(iid, "minutes")
        if not box:
            return
        x, y, w, h = box
        var = tk.StringVar(value=start)
        sp = ttk.Spinbox(self.tree, textvariable=var, justify="center", **spin)
        var.set(start)
        sp.place(x=x + 4, y=y, width=w - 8, height=h)
        sp.focus_set()
        sp.selection_range(0, "end")
        self._editor = (sp, var, key, old, iid)
        sp.bind("<Return>", lambda e: self._close_editor(commit=True, move=1))
        sp.bind("<KP_Enter>", lambda e: self._close_editor(commit=True, move=1))
        sp.bind("<Tab>", lambda e: (self._close_editor(commit=True, move=1), "break")[1])
        sp.bind("<Escape>", lambda e: self._close_editor(commit=False))
        sp.bind("<FocusOut>", lambda e: self._close_editor(commit=True))

    def _close_editor(self, commit: bool, move: int = 0):
        if self._editor is None:
            return
        sp, var, key, old, iid = self._editor
        self._editor = None
        if commit:
            raw = var.get().strip()
            if key == "total":
                m = parse_total(raw)
                if m is not None:
                    self.pending_total = None if m == old else m
                elif raw:
                    self.bell()
            else:
                try:
                    m = int(float(raw))
                except ValueError:
                    m = None
                if m is not None and 1 <= m <= 1440:
                    if m == old:
                        self.pending.pop(key, None)
                    else:
                        self.pending[key] = m
                elif m is not None or raw:
                    self.bell()
        sp.destroy()
        self._last = None
        self._refresh_tree()
        self._update_buttons()
        if move and iid != "total":      # Enter / Tab：跳到下一列繼續改
            nxt = str(int(iid) + move)
            if self.tree.exists(nxt):
                self.after_idle(lambda: self._open_editor(nxt))
            else:
                self.tree.focus_set()
        elif move:
            self.tree.focus_set()

    def discard_pending(self):
        self._close_editor(commit=False)
        self.pending = {}
        self.pending_total = None
        self._last = None
        self._refresh_tree()
        self._update_buttons()

    def _apply_to_ticked(self, info):
        """勾選的日子設定不同、又沒有改東西：把畫面上這一天的設定套用到所有勾選的日子。"""
        src = day_label(info["base_day"])
        if not messagebox.askyesno(t("套用到這幾天"),
                                   t("把{src}的設定（各自額度和共用總額度都一樣）套用到{days}？\n\n{when}。確定嗎？",
                                     src=src, days=self.edit_name(), when=self.when_text(tighter=True)),
                                   parent=self):
            return
        if self._commit(items=self._current()):
            self._last = None
            self._refresh_tree()
            self._update_buttons()

    def save_pending(self):
        self._close_editor(commit=True)
        if not self.has_pending():
            info = self.plan_info()
            if info and info.get("mixed"):
                self._apply_to_ticked(info)
            return
        if self.view == "shared" or (self.pending_total is not None and not self.pending):
            self._save_pending_total()
            return
        items = self._current()
        lines, up, down = [], False, False
        for x in items:
            new = self.pending.get((x["kind"], x["target"]))
            if new is None:
                continue
            lines.append(t("• {target}：{old} → {new} 分鐘", target=x['target'], old=x['minutes'], new=new))
            up, down = up or new > x["minutes"], down or new < x["minutes"]
            x["minutes"] = new
        if not self.editing_active() or self.today_mode() != "items":
            when = self.when_text(tighter=True)
        elif up and down:
            when = t("減少的立即生效；增加的{later}", later=self.when_text(tighter=False))
        else:
            when = self.when_text(tighter=not up)
        if not messagebox.askyesno(t("確認"), t("「{plan}」：\n{lines}\n\n{when}。確定嗎？",
                                               plan=self.edit_name(), lines="\n".join(lines), when=when),
                                   parent=self):
            return
        self.pending = {}
        if not self._send(items, t("修改 {n} 個額度", n=len(lines))):
            self._last = None
            self._refresh_tree()
        self._update_buttons()

    def _save_pending_total(self):
        new = self.pending_total
        if new is None:
            return
        cfg = self._shared_cfg()
        old = cfg["minutes"]
        when = self.when_text(tighter=new <= old, mode="shared")
        if not messagebox.askyesno(t("確認"), t("「{plan}」：\n共用總額度 {old} → {new}\n\n{when}。確定嗎？",
                                               plan=self.edit_name(), old=hm(old), new=hm(new), when=when),
                                   parent=self):
            return
        self.pending_total = None
        if not self._send_shared(minutes=new, summary=t("共用總額度 {old} → {new}", old=hm(old), new=hm(new))):
            self._last = None
            self._refresh_tree()
        self._update_buttons()

    # ------------------------------------------------------------ 額度模式
    def use_viewed_mode(self):
        """把勾選的日子改用目前在看的那一套（今天的模式下次重置才換）。"""
        new = self.view
        if not self.plan_info() or new == self.plan_mode():
            return
        if self.editing_active():
            when = mode_switch_when(self.today_mode(), new, True, self.status.get("allowance_reset", "07:00"))
            if len(self.ticked) > 1:
                when += t("（其他勾選的日子到那一天才生效）")
        else:
            when = self.when_text(tighter=True)
        if new == "shared":
            cfg = self._shared_cfg()
            detail = t("共用總額度 每天 {hm}：{members}", hm=hm(cfg["minutes"]),
                       members=_sep().join(x["target"] for x in cfg["items"]) or t("（沒有網站或程式）"))
            if not cfg["items"]:
                detail += "\n\n" + t("注意：共用總額度還沒有加入任何網站或程式，等於沒有限制。")
        else:
            items = self._current()
            detail = _sep().join(describe_allowance(a) for a in items) or t("（沒有額度）")
        if not messagebox.askyesno(t("確認"), t("「{plan}」改用{mode}？\n\n{detail}\n\n{when}。確定嗎？",
                                               plan=self.edit_name(), mode=mode_name(new), detail=detail, when=when),
                                   parent=self):
            return
        self._close_editor(commit=False)
        r = self._commit(mode=new)
        if r:
            messagebox.showinfo(t("每日額度"), t("已儲存：{summary}", summary=t("改用{mode}", mode=mode_name(new))),
                                parent=self)

    # ------------------------------------------------------------ 動作
    def _call(self, msg) -> dict | None:
        r = self.app.call(msg)
        if r and r.get("ok"):
            self.update_status(r)
            return r
        return None

    def cancel_override(self):
        if messagebox.askyesno(t("取消臨時切換"), t("恢復每週的額度設定？\n\n如果因此變得比較鬆，要到下次重置才生效。"),
                               parent=self):
            self._call({"cmd": "set_profile_override", "profile": None})

    def save_reset(self):
        try:
            v = f"{int(self.var_rh.get()):02d}:{int(self.var_rm.get()):02d}"
        except ValueError:
            messagebox.showwarning(t("每日額度"), t("請輸入正確的時間"), parent=self)
            return
        cur = self.status.get("allowance_reset", "07:00")
        if v == cur and not self.status.get("allowance_reset_next"):
            return
        if not messagebox.askyesno(t("確認"), t("重置時間改成每天 {v}？\n\n為了避免一改就立刻拿到新的額度，"
                                               "會在下一次重置（目前是 {cur}）之後才生效。", v=v, cur=cur), parent=self):
            return
        self._call({"cmd": "set_allowance_reset", "value": v})

    # ------------------------------------------------------------ 動作：額度項目
    def _send(self, items, summary: str) -> dict | None:
        r = self._commit(items)
        if r:
            messagebox.showinfo(t("每日額度"), t("已儲存：{summary}", summary=summary), parent=self)
        return r

    def _send_shared(self, members=None, minutes=None, summary: str = "") -> dict | None:
        """存共用總額度（成員 / 分鐘數），各自額度和模式不變。"""
        cfg = self._shared_cfg()
        new = {"items": cfg["items"] if members is None else members,
               "minutes": cfg["minutes"] if minutes is None else minutes}
        r = self._commit(shared=new)
        if r:
            messagebox.showinfo(t("每日額度"), t("已儲存：{summary}", summary=summary), parent=self)
        return r

    def save_items(self, items) -> dict | None:
        """給推薦視窗用：直接存到勾選的日子的各自額度（不跳成功訊息）。"""
        return self._commit(items)

    def viewed_allowances(self) -> list[dict]:
        """推薦視窗用：額度分頁現在顯示的那一份清單（各自額度或共用總額度的成員）。"""
        return self._members() if self.view == "shared" else self._current()

    def save_shared_members(self, add: list[dict]) -> dict | None:
        """給推薦視窗用：加進勾選的日子的共用總額度（不跳成功訊息）。"""
        cfg = self._shared_cfg()
        have = {(x["kind"], x["target"]) for x in cfg["items"]}
        new = cfg["items"] + [{"kind": a["kind"], "target": a["target"]} for a in add if (a["kind"], a["target"]) not in have]
        return self._commit(shared={"items": new, "minutes": cfg["minutes"]})

    def recommend(self):
        from focuslock.gui_recommend import RecommendDialog
        RecommendDialog(self.app)

    def earn(self):
        from focuslock.gui_earn import EarnDialog
        EarnDialog(self.app)

    def use_allowance_token(self):
        """額度重置券：把一個已用完的額度（或共用總額度）從頭再給一次。每週 3 張，用完只能學習換時間。"""
        st = self.status
        out = self._ticket_candidates()
        if not out:
            messagebox.showinfo(t("額度重置券"), t("目前沒有用完的額度。"), parent=self)
            return
        active = self.editing_active()
        sel = self._selected() if active else None
        sel_total = active and self._total_selected()
        a = next((x for x in out if (sel_total and x["kind"] == "total")
                  or (sel and (x["kind"], x["target"]) == (sel["kind"], sel["target"]))), None)
        if a is None:
            if len(out) > 1:
                messagebox.showinfo(t("額度重置券"), t("有好幾個額度用完了，請先在列表選要重置的那一個。"), parent=self)
                return
            a = out[0]
        left = st.get("allowance_tokens_left", 0)
        if left <= 0:
            if messagebox.askyesno(t("額度重置券"), t("本週的額度重置券已經用完了（下週一補充）。\n\n要用「換時間」學習來加時嗎？"),
                                   parent=self):
                self.earn()
            return
        label = t("共用總額度") if a["kind"] == "total" else a["target"]
        total = int(a.get("limit", a["minutes"] * 60) // 60)
        msg = t("「{target}」今天的額度重新給一次：再用 {total} 分鐘才會封鎖。\n\n"
                "會用掉 1 張額度重置券（本週剩 {left} 張，用完只能學習換時間）。確定嗎？",
                target=label, total=total, left=left)
        if not messagebox.askyesno(t("使用額度重置券"), msg, parent=self):
            return
        r = self._call({"cmd": "use_allowance_token", "kind": a["kind"], "target": a["target"]})
        if r:
            self.app.render()
            messagebox.showinfo(t("額度重置券"), t("已重置「{target}」。本週剩 {left} 張額度重置券。",
                                                  target=label, left=r.get('allowance_tokens_left', 0)),
                                parent=self)

    def delete_selected(self):
        m = self._selected_member()
        if m is not None:
            if messagebox.askyesno(t("刪除"), t("從「{plan}」的共用總額度刪除「{item}」？\n\n刪除屬於放寬：{when}。",
                                               plan=self.edit_name(), item=m["target"],
                                               when=self.when_text(tighter=False, mode="shared")), parent=self):
                self._send_shared(members=[x for x in self._members() if x != m],
                                  summary=t("刪除 {target}", target=m['target']))
            return
        a = self._selected()
        if not a:
            return
        if messagebox.askyesno(t("刪除額度"), t("從「{plan}」刪除「{item}」？\n\n刪除屬於放寬：{when}。",
                                               plan=self.edit_name(), item=describe_allowance(a),
                                               when=self.when_text(tighter=False)), parent=self):
            self._send([x for x in self._current() if (x["kind"], x["target"]) != (a["kind"], a["target"])],
                       t("刪除 {target}", target=a['target']))

    def add_dialog(self):
        self._dialog(None)

    def _dialog(self, existing: dict | None):
        shared_view = self.view == "shared" and not existing
        win = tk.Toplevel(self)
        win.title(t("新增到共用總額度") if shared_view else (t("修改額度") if existing else t("新增額度")))
        win.transient(self.winfo_toplevel())
        win.grab_set()
        win.resizable(False, False)
        kind = tk.StringVar(value=existing["kind"] if existing else "site")
        target = tk.StringVar(value=existing["target"] if existing else "")
        minutes = tk.StringVar(value=str(existing["minutes"]) if existing else "30")

        ttk.Label(win, text=t("套用到：{plan}", plan=self.edit_name()), foreground=MUTED).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 0))
        ttk.Label(win, text=t("類型"), font=(FONT, 10, "bold")).grid(row=1, column=0, sticky="w", padx=16, pady=(8, 4))
        kf = ttk.Frame(win)
        kf.grid(row=2, column=0, sticky="w", padx=16)
        for text, val in ((t("網站"), "site"), (t("程式"), "app")):
            rb = ttk.Radiobutton(kf, text=text, value=val, variable=kind)
            rb.pack(side="left", padx=(0, 12))
            if existing:
                rb.state(["disabled"])
        ttk.Label(win, text=t("網站或程式"), font=(FONT, 10, "bold")).grid(row=3, column=0, sticky="w", padx=16, pady=(12, 4))
        ent = ttk.Entry(win, textvariable=target, width=30)
        ent.grid(row=4, column=0, sticky="w", padx=16)
        if existing:
            ent.state(["disabled"])
        ttk.Label(win, text=t("例如 youtube.com（含子網域）或 discord.exe"), foreground=MUTED).grid(
            row=5, column=0, sticky="w", padx=16)
        if shared_view:
            ttk.Label(win, foreground=MUTED, wraplength=320, justify="left",
                      text=t("共用總額度的網站／程式沒有自己的分鐘數，全部共用一份時間。")).grid(
                row=6, column=0, sticky="w", padx=16, pady=(12, 0))
        else:
            ttk.Label(win, text=t("每天最多（分鐘）"), font=(FONT, 10, "bold")).grid(row=6, column=0, sticky="w", padx=16, pady=(12, 4))
            sf = ttk.Frame(win)
            sf.grid(row=7, column=0, sticky="w", padx=16)
            ttk.Spinbox(sf, from_=1, to=1440, width=6, textvariable=minutes).pack(side="left")

        def save():
            tgt = target.get().strip()
            if not tgt:
                messagebox.showwarning(t("每日額度"), t("請輸入網站或程式"), parent=win)
                return
            if shared_view:
                members = self._members()
                if any((x["kind"], x["target"]) == (kind.get(), tgt) for x in members):
                    messagebox.showinfo(t("每日額度"), t("「{target}」已經在共用總額度裡了", target=tgt), parent=win)
                    return
                if not messagebox.askyesno(t("確認"), t("在「{plan}」的共用總額度新增：\n\n{summary}\n\n{when}。確定嗎？",
                                                       plan=self.edit_name(), summary=tgt,
                                                       when=self.when_text(tighter=True, mode="shared")), parent=win):
                    return
                win.destroy()
                self._send_shared(members=members + [{"kind": kind.get(), "target": tgt}],
                                  summary=t("新增 {n} 個項目", n=1))
                return
            try:
                m = int(minutes.get())
            except ValueError:
                messagebox.showwarning(t("每日額度"), t("分鐘數請輸入整數"), parent=win)
                return
            items = self._current()
            k = (kind.get(), existing["target"] if existing else tgt)
            match = next((x for x in items if (x["kind"], x["target"]) == k), None)
            if existing or match:
                old = (match or existing)["minutes"]
                for x in items:
                    if (x["kind"], x["target"]) == k:
                        x["minutes"] = m
                when = self.when_text(tighter=m <= old)
                summary = t("{target} 每天 {old} → {new} 分鐘", target=k[1], old=old, new=m)
            else:
                items.append({"kind": kind.get(), "target": tgt, "minutes": m})
                when = self.when_text(tighter=True)
                summary = t("{target} 每天 {m} 分鐘", target=tgt, m=m)
            if not messagebox.askyesno(t("確認"), t("「{plan}」：{summary}\n\n{when}。確定嗎？",
                                                   plan=self.edit_name(), summary=summary, when=when), parent=win):
                return
            win.destroy()
            self._send(items, summary)
        bf = ttk.Frame(win)
        bf.grid(row=8, column=0, sticky="e", padx=16, pady=14)
        ttk.Button(bf, text=t("取消"), command=win.destroy).pack(side="right")
        ttk.Button(bf, text=t("儲存"), command=save).pack(side="right", padx=6)

"""FocusLock 介面的「每日額度」分頁。

* 額度方案：例如「平日」「假日」「考試週」，各自一組額度。
* 平日 / 假日自動套用不同方案；也可以臨時切換到某個方案到某一天為止。
* 每天在重置時間（預設 07:00）照今天的方案重新開始；用完封鎖到下次重置。
* 收緊（新增、減少分鐘、換到更嚴的方案）立即生效；放寬要等下次重置，避免一時衝動。
"""
from __future__ import annotations

import time
import tkinter as tk
from datetime import date, timedelta
from tkinter import messagebox, simpledialog, ttk

from focuslock import i18n
from focuslock.core import WEEKDAY_NAMES, describe_allowance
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


class AllowancePicker(tk.Toplevel):
    """勾選常用網站 / 程式，一次加到目前編輯的方案。已經有額度的會顯示目前分鐘數（要改請直接點列表裡的分鐘數）。"""

    def __init__(self, tab: "AllowanceTab"):
        from focuslock.catalog import APP_CATEGORIES, SITE_CATEGORIES, category_label, item_label
        from focuslock.gui_picker import Scrollable
        super().__init__(tab)
        self.tab = tab
        self.title(t("勾選常用網站與程式的每日額度"))
        self.geometry("680x640")
        self.transient(tab.winfo_toplevel())
        self.grab_set()
        existing = {(a["kind"], a["target"]): a["minutes"] for a in tab._current()}
        ttk.Label(self, foreground=MUTED, wraplength=650, justify="left",
                  text=t("加到方案「{plan}」。勾選要限制的項目並設定每天最多幾分鐘。"
                         "已經有額度的項目顯示目前設定，要修改請直接點列表裡的分鐘數。",
                         plan=tab.edit_name())).pack(anchor="w", padx=12, pady=(10, 4))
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
                    sp = ttk.Spinbox(cell, from_=1, to=1440, width=5, textvariable=mins_var)
                    sp.pack(side="left")
                    ttk.Label(cell, text=t("分/天")).pack(side="left", padx=(2, 0))
                    if have is not None:
                        cb.state(["disabled"])
                        sp.state(["disabled"])
                        self._keep += [var, mins_var]
                    else:
                        self.rows.append((kind, target, name, var, mins_var))
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=10)
        ttk.Button(bar, text=t("取消"), command=self.destroy).pack(side="right")
        ttk.Button(bar, text=t("新增勾選的額度"), command=self.apply).pack(side="right", padx=6)

    def apply(self):
        new = []
        for kind, target, name, var, mins_var in self.rows:
            if not var.get():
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
        summary = _sep().join(t("{target} {m} 分", target=a["target"], m=a["minutes"]) for a in new)
        if not messagebox.askyesno(t("確認"), t("在方案「{plan}」新增：\n\n{summary}\n\n{when}。確定嗎？",
                                               plan=self.tab.edit_name(), summary=summary,
                                               when=self.tab.when_text(tighter=True)), parent=self):
            return
        self.destroy()
        self.tab._send(self.tab._current() + new, t("新增 {n} 個額度", n=len(new)))


class AllowanceTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app
        self.status: dict = {}
        self.edit_id = None          # 正在編輯的方案
        self._seen_active = None     # 上次看到的「今天的方案」：一變（重置、臨時切換）就跟著切過去
        self._last = None
        self.pending: dict = {}      # (kind, target) -> 新分鐘數：在列表裡直接改、按「儲存變更」才送出
        self._editor = None          # 正在輸入分鐘數的 Spinbox
        self._build()

    # ------------------------------------------------------------ 方案資料
    def profiles(self) -> list[dict]:
        return self.status.get("allowance_profiles", [])

    def profile(self, pid):
        return next((p for p in self.profiles() if p["id"] == pid), None)

    def edit_name(self) -> str:
        p = self.profile(self.edit_id)
        return p["name"] if p else ""

    def _current(self) -> list[dict]:
        p = self.profile(self.edit_id)
        return [dict(a) for a in (p["items"] if p else [])]

    def editing_active(self) -> bool:
        return self.edit_id == self.status.get("active_profile")

    def when_text(self, tighter: bool) -> str:
        if not self.editing_active():
            return t("這個方案今天沒在用，下次使用時生效")
        return t("立即生效") if tighter else t("下次重置（{reset}）後才生效（放寬）",
                                                reset=self.status.get('allowance_reset', '07:00'))

    # ------------------------------------------------------------ 版面
    def _build(self):
        ttk.Label(self, text=t("每日額度"), font=(FONT, 12, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
        self.lbl_today = ttk.Label(self, text="", font=(FONT, 10, "bold"), foreground=OK)
        self.lbl_today.pack(anchor="w", padx=12)
        self.lbl_sub = ttk.Label(self, text="", foreground=MUTED, wraplength=680, justify="left")
        self.lbl_sub.pack(anchor="w", padx=12)

        # 方案：平日 / 假日套用、臨時切換
        plan = ttk.LabelFrame(self, text=t("方案"))
        plan.pack(fill="x", padx=12, pady=(6, 4))
        r1 = ttk.Frame(plan)
        r1.pack(fill="x", padx=8, pady=(6, 2))
        ttk.Label(r1, text=t("平日（一～五）用")).pack(side="left")
        self.cmb_weekday = ttk.Combobox(r1, state="readonly", width=10)
        self.cmb_weekday.pack(side="left", padx=(4, 12))
        ttk.Label(r1, text=t("假日（六、日）用")).pack(side="left")
        self.cmb_weekend = ttk.Combobox(r1, state="readonly", width=10)
        self.cmb_weekend.pack(side="left", padx=4)
        for cmb in (self.cmb_weekday, self.cmb_weekend):
            cmb.bind("<<ComboboxSelected>>", lambda e: self.save_days())
        self.btn_cancel_ov = ttk.Button(r1, text=t("取消臨時切換"), command=self.cancel_override)
        self.btn_cancel_ov.pack(side="right")
        ttk.Button(r1, text=t("臨時切換…"), command=self.override_dialog).pack(side="right", padx=6)
        r2 = ttk.Frame(plan)
        r2.pack(fill="x", padx=8, pady=(2, 6))
        ttk.Label(r2, text=t("編輯方案：")).pack(side="left")
        self.cmb_edit = ttk.Combobox(r2, state="readonly", width=12)
        self.cmb_edit.pack(side="left")
        self.cmb_edit.bind("<<ComboboxSelected>>", lambda e: self._select_edit())
        ttk.Button(r2, text=t("新增方案"), command=self.new_profile).pack(side="left", padx=(8, 0))
        ttk.Button(r2, text=t("複製這個方案"), command=self.copy_profile).pack(side="left", padx=4)
        ttk.Button(r2, text=t("重新命名"), command=self.rename_profile).pack(side="left")
        ttk.Button(r2, text=t("刪除方案"), command=self.delete_profile).pack(side="left", padx=4)

        box = ttk.Frame(self)
        box.pack(fill="both", expand=True, padx=12, pady=4)
        self.tree = ttk.Treeview(box, columns=("kind", "minutes", "used", "state"), show="tree headings",
                                 height=7, selectmode="browse")
        self.tree.heading("#0", text=t("網站 / 程式"), anchor="w")      # 第一欄：圖示＋名稱
        self.tree.column("#0", width=190, anchor="w")
        self.icons = shared(self, 20)
        self.icons.subscribe(self._icons_ready)
        for col, text, width, anchor in (("kind", t("類型"), 50, "center"),
                                         ("minutes", t("每天額度（點一下修改）"), 160, "center"),
                                         ("used", t("今天 已用 / 可用"), 150, "center"),
                                         ("state", t("狀態"), 150, "center")):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor)
        self.tree.tag_configure("out", foreground=WARN)
        self.tree.tag_configure("idle", foreground="#8a8a8a")
        self.tree.tag_configure("changed", background=COLORS["accent_soft"], foreground=COLORS["accent"])
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())
        self.tree.bind("<Button-1>", self._on_click, add="+")
        self.tree.bind("<Double-1>", self._on_double)
        self.tree.bind("<Button-3>", self._on_right_click)
        self.tree.bind("<Return>", lambda e: self._open_editor(self.tree.focus()))

        row = ttk.Frame(self)
        row.pack(fill="x", padx=12)
        ttk.Button(row, text=t("✓ 勾選常用…"), command=lambda: AllowancePicker(self)).pack(side="left")
        ttk.Button(row, text=t("新增其他…"), command=self.add_dialog).pack(side="left", padx=(4, 0))
        txt_del = t("刪除")
        self.btn_del = ttk.Button(row, text=txt_del, width=max(6, len(txt_del) + 1), command=self.delete_selected)
        self.btn_del.pack(side="left", padx=4)
        self.btn_save = ttk.Button(row, text=t("儲存變更"), style="Accent.TButton", command=self.save_pending)
        self.btn_save.pack(side="left", padx=(8, 0))
        txt_discard = t("放棄")
        self.btn_discard = ttk.Button(row, text=txt_discard, width=max(6, len(txt_discard) + 1),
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
        self._update_buttons()

    # ------------------------------------------------------------ 狀態
    def update_status(self, st: dict):
        first = not self.status
        self.status = st
        profs = self.profiles()
        names = [p["name"] for p in profs]
        active_id = st.get("active_profile")
        if self.edit_id is None or not self.profile(self.edit_id):
            self.edit_id = active_id or (profs[0]["id"] if profs else None)
            self._seen_active = active_id
        elif active_id != self._seen_active:
            # 今天的方案換了（例如 07:00 重置從 Weekday 變 Weekend）→ 畫面跟著切到今天的方案。
            # 正在改分鐘（有還沒儲存的變更）時先不切，等儲存或放棄之後再切。
            if not self.pending and self._editor is None:
                self.edit_id = active_id or self.edit_id
                self._seen_active = active_id
                self._last = None
        for cmb in (self.cmb_edit, self.cmb_weekday, self.cmb_weekend):
            if list(cmb["values"]) != names:
                cmb["values"] = names
        days = st.get("profile_days", [])
        if days:
            self.cmb_weekday.set(self.profile(days[0])["name"] if self.profile(days[0]) else "")
            self.cmb_weekend.set(self.profile(days[5])["name"] if self.profile(days[5]) else "")
        self.cmb_edit.set(self.edit_name())
        if first:
            self.var_rh.set(st.get("allowance_reset", "07:00")[:2])
            self.var_rm.set(st.get("allowance_reset", "07:00")[3:])

        # 今天 / 明天 / 臨時切換
        act, tom = self.profile(st.get("active_profile")), self.profile(st.get("tomorrow_profile"))
        today = st.get("allowance_day", date.today().isoformat())
        ov = st.get("profile_override")
        self.lbl_today.config(text=t("今天 {day} 使用：{plan}", day=mmdd(today), plan=act['name'] if act else '—')
                                   + (t("　（臨時切換到 {until}）", until=mmdd(ov['until'])) if ov else ""))
        nr = st.get("next_reset_wall", 0)
        self.lbl_sub.config(text=t("下次重置：{when}，之後使用「{plan}」。"
                                   "新增、減少分鐘、換到更嚴的方案立即生效；放寬要等下次重置。",
                                   when=time.strftime('%m/%d %H:%M', time.localtime(nr)) if nr else '—',
                                   plan=tom['name'] if tom else '—'))
        self.btn_cancel_ov.state(["!disabled"] if ov else ["disabled"])

        nxt = st.get("allowances_next")
        if nxt:
            desc = _sep().join(describe_allowance(a) for a in nxt["items"]) or t("（沒有額度）")
            p = self.profile(nxt.get("profile"))
            self.lbl_pending.config(text=t("⏳ 下次重置後（{day}）改用「{plan}」：{desc}",
                                           day=mmdd(nxt['from']), plan=p['name'] if p else '', desc=desc))
        else:
            self.lbl_pending.config(text="")
        pr = st.get("allowance_reset_next")
        self.lbl_reset.config(text=t("⏳ 下次重置後改成 {time}", time=pr) if pr
                              else t("目前：{time}", time=st.get('allowance_reset', '07:00')))
        self._refresh_tree()
        self._update_buttons()

    def _refresh_tree(self):
        st = self.status
        items = self._current()
        eff = {(a["kind"], a["target"]): a for a in st.get("allowances", [])}
        active = self.editing_active()
        if self._editor is not None:     # 正在輸入時不要重畫（不然輸入框會跑掉）
            return
        self.pending = {k: v for k, v in self.pending.items() if any((a["kind"], a["target"]) == k for a in items)}
        snap = (self.edit_id, active, [(a["target"], a["minutes"]) for a in items], tuple(sorted(self.pending.items())),
                [(a["target"], a["minutes"], int(a.get("used", 0)), a.get("exhausted")) for a in eff.values()],
                i18n.LANG)
        if snap == self._last:
            return
        self._last = snap
        sel = self.tree.selection()
        self.tree.delete(*self.tree.get_children())
        for i, a in enumerate(items):
            e = eff.get((a["kind"], a["target"]))
            kind = t("網站") if a["kind"] == "site" else t("程式")
            new = self.pending.get((a["kind"], a["target"]))
            mcell = (t("{old} → {new} 分（未儲存）", old=a['minutes'], new=new) if new is not None
                     else t("{n} 分  ✎", n=a['minutes']))
            if not active:
                vals, tags = (kind, mcell, "—", t("今天沒用這個方案")), ("idle",)
            elif not e:
                vals, tags = (kind, mcell, "—", t("下次重置後生效")), ()
            else:
                used, limit = e.get("used", 0.0), e.get("limit", e["minutes"] * 60)
                extra = t("（方案 {n} 分，下次重置後）", n=a['minutes']) if e["minutes"] != a["minutes"] else ""
                if e.get("bonus"):
                    extra = t("（含換時間 +{bonus}）", bonus=e['bonus']) + extra
                if e.get("resets"):
                    extra = t("（用過額度券 ×{n}）", n=e['resets']) + extra
                if e.get("exhausted"):
                    state, tags = t("🔒 已用完・可用額度券"), ("out",)
                elif used >= limit:
                    state, tags = t("已用完（今天已用重置券）"), ()
                else:
                    left = limit - used
                    # 不到 1 分鐘時顯示秒數，免得看起來像「剩 0 分卻沒封鎖」
                    state, tags = t("剩 {left}", left=clock(left)), ()   # 每秒倒數，例如「剩 8:42」
                vals = (kind, mcell, t("{used} / {limit} 分{extra}", used=mins(used), limit=int(limit // 60),
                                       extra=extra), state)
            if new is not None:
                tags = ("changed",)
            self.tree.insert("", "end", iid=str(i), tags=tags, values=vals, text=" " + a["target"],
                             image=self.icons.get(a["kind"], a["target"]))
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel)

    def _selected(self):
        sel = self.tree.selection()
        items = self._current()
        return items[int(sel[0])] if sel and int(sel[0]) < len(items) else None

    def _icons_ready(self):
        self._last = None                # 網站圖示下載好了 → 重畫列表
        self._refresh_tree()

    def _update_buttons(self):
        self.btn_del.state(["!disabled"] if self._selected() is not None else ["disabled"])
        st = self.status
        if st:
            self.btn_atoken.config(text=t("🎟 使用額度券（剩 {left}/{per}）",
                                          left=st.get('allowance_tokens_left', 0),
                                          per=st.get('allowance_tokens_per_week', 3)))
            out = [a for a in st.get("allowances", []) if a.get("exhausted")]
            self.btn_atoken.state(["!disabled"] if out else ["disabled"])
            self.btn_atoken.config(style="Accent.TButton" if out and st.get("allowance_tokens_left", 0) else "TButton")
        n = len(self.pending)
        self.btn_save.config(text=t("儲存變更（{n}）", n=n) if n else t("儲存變更"))
        for b in (self.btn_save, self.btn_discard):
            b.state(["!disabled"] if n else ["disabled"])

    # ------------------------------------------------------------ 直接在列表裡改分鐘
    def _on_click(self, ev):
        if self.tree.identify_region(ev.x, ev.y) == "cell" and self.tree.column(self.tree.identify_column(ev.x), "id") == "minutes":
            iid = self.tree.identify_row(ev.y)
            if iid:
                self.after_idle(lambda: self._open_editor(iid))

    def _on_right_click(self, ev):
        iid = self.tree.identify_row(ev.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        a = self._selected()
        e = next((x for x in self.status.get("allowances", [])
                  if a and (x["kind"], x["target"]) == (a["kind"], a["target"])), None) if self.editing_active() else None
        m = tk.Menu(self, tearoff=0)
        left = self.status.get("allowance_tokens_left", 0)
        if e and e.get("exhausted"):
            m.add_command(label=t("🎟 用額度券重置「{target}」（本週剩 {left} 張）", target=a['target'], left=left),
                          command=self.use_allowance_token)
        else:
            m.add_command(label=t("🎟 用額度券（這個額度還沒用完）"), state="disabled")
        m.add_command(label=t("🎓 換時間…"), command=self.earn)
        m.add_separator()
        m.add_command(label=t("修改分鐘"), command=lambda: self._open_editor(iid))
        m.add_command(label=t("刪除"), command=self.delete_selected)
        try:
            m.tk_popup(ev.x_root, ev.y_root)
        finally:
            m.grab_release()

    def _on_double(self, ev):
        iid = self.tree.identify_row(ev.y)
        if iid:
            self._open_editor(iid)

    def _open_editor(self, iid):
        if not iid or self._editor is not None:
            return
        items = self._current()
        a = items[int(iid)] if int(iid) < len(items) else None
        if not a:
            return
        self.tree.selection_set(iid)
        self.tree.see(iid)
        self.update_idletasks()
        box = self.tree.bbox(iid, "minutes")
        if not box:
            return
        x, y, w, h = box
        key = (a["kind"], a["target"])
        var = tk.StringVar(value=str(self.pending.get(key, a["minutes"])))
        sp = ttk.Spinbox(self.tree, from_=1, to=1440, increment=5, textvariable=var, justify="center")
        sp.place(x=x + 4, y=y, width=w - 8, height=h)
        sp.focus_set()
        sp.selection_range(0, "end")
        self._editor = (sp, var, key, a["minutes"], iid)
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
            try:
                m = int(float(var.get().strip()))
            except ValueError:
                m = None
            if m is not None and 1 <= m <= 1440:
                if m == old:
                    self.pending.pop(key, None)
                else:
                    self.pending[key] = m
            elif m is not None or var.get().strip():
                self.bell()
        sp.destroy()
        self._last = None
        self._refresh_tree()
        self._update_buttons()
        if move:                         # Enter / Tab：跳到下一列繼續改
            nxt = str(int(iid) + move)
            if self.tree.exists(nxt):
                self.after_idle(lambda: self._open_editor(nxt))
            else:
                self.tree.focus_set()

    def discard_pending(self):
        self._close_editor(commit=False)
        self.pending = {}
        self._last = None
        self._refresh_tree()
        self._update_buttons()

    def save_pending(self):
        self._close_editor(commit=True)
        if not self.pending:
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
        if not self.editing_active():
            when = self.when_text(tighter=True)
        elif up and down:
            when = t("減少的立即生效；增加的{later}", later=self.when_text(tighter=False))
        else:
            when = self.when_text(tighter=not up)
        if not messagebox.askyesno(t("確認"), t("方案「{plan}」：\n{lines}\n\n{when}。確定嗎？",
                                               plan=self.edit_name(), lines="\n".join(lines), when=when),
                                   parent=self):
            return
        self.pending = {}
        if not self._send(items, t("修改 {n} 個額度", n=len(lines))):
            self._last = None
            self._refresh_tree()
        self._update_buttons()

    def _select_edit(self):
        p = next((p for p in self.profiles() if p["name"] == self.cmb_edit.get()), None)
        if p and p["id"] != self.edit_id and self.pending:
            if not messagebox.askyesno(t("每日額度"), t("「{plan}」有 {n} 項修改還沒儲存，要放棄嗎？",
                                                       plan=self.edit_name(), n=len(self.pending)),
                                       parent=self):
                self.cmb_edit.set(self.edit_name())
                return
            self._close_editor(commit=False)
            self.pending = {}
        if p:
            self.edit_id = p["id"]
            self._last = None
            self.update_status(self.status)

    # ------------------------------------------------------------ 動作：方案
    def _call(self, msg) -> dict | None:
        r = self.app.call(msg)
        if r and r.get("ok"):
            self.update_status(r)
            return r
        return None

    def _ask_name(self, title, initial="") -> str | None:
        name = simpledialog.askstring(title, t("方案名稱（例如：平日、假日、考試週）："), initialvalue=initial, parent=self)
        return name.strip() if name and name.strip() else None

    def new_profile(self):
        name = self._ask_name(t("新增方案"))
        if name:
            r = self._call({"cmd": "save_profile", "id": None, "name": name, "items": []})
            if r:
                self.edit_id = next((p["id"] for p in reversed(r["allowance_profiles"]) if p["name"] == name[:20]), None)
                self._last = None
                self.update_status(r)

    def copy_profile(self):
        src = self.profile(self.edit_id)
        if not src:
            return
        name = self._ask_name(t("複製方案"), t("{name} 複本", name=src["name"]))
        if name:
            r = self._call({"cmd": "save_profile", "id": None, "name": name, "items": src["items"]})
            if r:
                self.edit_id = next((p["id"] for p in reversed(r["allowance_profiles"]) if p["name"] == name[:20]), None)
                self._last = None
                self.update_status(r)

    def rename_profile(self):
        p = self.profile(self.edit_id)
        if p:
            name = self._ask_name(t("重新命名"), p["name"])
            if name and name != p["name"]:
                self._call({"cmd": "save_profile", "id": p["id"], "name": name, "items": p["items"]})

    def delete_profile(self):
        p = self.profile(self.edit_id)
        if p and messagebox.askyesno(t("刪除方案"), t("確定要刪除方案「{plan}」嗎？", plan=p['name']), parent=self):
            if self._call({"cmd": "delete_profile", "id": p["id"]}):
                self.edit_id = None
                self._last = None
                self.update_status(self.status)

    def save_days(self):
        wd = next((p for p in self.profiles() if p["name"] == self.cmb_weekday.get()), None)
        we = next((p for p in self.profiles() if p["name"] == self.cmb_weekend.get()), None)
        if not (wd and we):
            return
        days = [wd["id"]] * 5 + [we["id"]] * 2
        if days == self.status.get("profile_days"):
            return
        if not messagebox.askyesno(t("確認"), t("平日用「{wd}」、假日用「{we}」。\n\n"
                                               "如果今天的方案因此變得比較鬆，要到下次重置才生效。確定嗎？",
                                               wd=wd['name'], we=we['name']), parent=self):
            self.update_status(self.status)
            return
        self._call({"cmd": "set_profile_days", "days": days})

    def override_dialog(self):
        profs = self.profiles()
        win = tk.Toplevel(self)
        win.title(t("臨時切換方案"))
        win.transient(self.winfo_toplevel())
        win.grab_set()
        win.resizable(False, False)
        ttk.Label(win, text=t("臨時改用哪個方案"), font=(FONT, 10, "bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 4))
        cmb = ttk.Combobox(win, state="readonly", values=[p["name"] for p in profs], width=16)
        cmb.set(self.edit_name())
        cmb.grid(row=1, column=0, sticky="w", padx=16)
        ttk.Label(win, text=t("持續幾天（含今天）"), font=(FONT, 10, "bold")).grid(row=2, column=0, sticky="w", padx=16, pady=(12, 4))
        f = ttk.Frame(win)
        f.grid(row=3, column=0, sticky="w", padx=16)
        n = tk.StringVar(value="7")
        ttk.Spinbox(f, from_=1, to=366, width=5, textvariable=n).pack(side="left")
        lbl = ttk.Label(f, text="", foreground=MUTED)
        lbl.pack(side="left", padx=8)
        today = date.fromisoformat(self.status.get("allowance_day", date.today().isoformat()))

        def until():
            try:
                k = max(1, int(n.get()))
            except ValueError:
                return None
            return (today + timedelta(days=k - 1)).isoformat()

        def preview(*_):
            u = until()
            lbl.config(text=t("到 {day} 為止，之後自動恢復平日 / 假日方案", day=mmdd(u)) if u else t("請輸入天數"))
        n.trace_add("write", preview)
        preview()
        q = ttk.Frame(win)
        q.grid(row=4, column=0, sticky="w", padx=16, pady=(6, 0))
        for label, k in ((t("只有今天"), 1), (t("這週"), 7 - today.weekday()), (t("7 天"), 7), (t("14 天"), 14)):
            ttk.Button(q, text=label, width=max(8, len(label) + 1),
                       command=lambda k=k: n.set(str(k))).pack(side="left", padx=(0, 4))

        def go():
            p = next((p for p in profs if p["name"] == cmb.get()), None)
            u = until()
            if not (p and u):
                return
            if not messagebox.askyesno(t("確認"), t("從今天到 {day} 改用「{plan}」。\n\n"
                                                   "比現在嚴格的部分立即生效，比較鬆的部分要到下次重置才生效。確定嗎？",
                                                   day=mmdd(u), plan=p['name']), parent=win):
                return
            win.destroy()
            self._call({"cmd": "set_profile_override", "profile": p["id"], "until": u})
        b = ttk.Frame(win)
        b.grid(row=5, column=0, sticky="e", padx=16, pady=14)
        ttk.Button(b, text=t("取消"), command=win.destroy).pack(side="right")
        ttk.Button(b, text=t("切換"), command=go).pack(side="right", padx=6)

    def cancel_override(self):
        if messagebox.askyesno(t("取消臨時切換"), t("恢復平日 / 假日方案？\n\n如果因此變得比較鬆，要到下次重置才生效。"),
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
        p = self.profile(self.edit_id)
        if not p:
            return None
        r = self._call({"cmd": "save_profile", "id": p["id"], "name": p["name"], "items": items})
        if r:
            messagebox.showinfo(t("每日額度"), t("已儲存：{summary}", summary=summary), parent=self)
        return r

    def save_items(self, items) -> dict | None:
        """給推薦視窗用：直接存到目前編輯的方案（不跳成功訊息）。"""
        p = self.profile(self.edit_id)
        return self._call({"cmd": "save_profile", "id": p["id"], "name": p["name"], "items": items}) if p else None

    def recommend(self):
        from focuslock.gui_recommend import RecommendDialog
        RecommendDialog(self.app)

    def earn(self):
        from focuslock.gui_earn import EarnDialog
        EarnDialog(self.app)

    def use_allowance_token(self):
        """額度重置券：把一個已用完的額度從頭再給一次。每週 3 張，用完只能學習換時間。"""
        st = self.status
        out = [a for a in st.get("allowances", []) if a.get("exhausted")]
        if not out:
            messagebox.showinfo(t("額度重置券"), t("目前沒有用完的額度。"), parent=self)
            return
        sel = self._selected() if self.editing_active() else None
        a = next((x for x in out if sel and (x["kind"], x["target"]) == (sel["kind"], sel["target"])), None)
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
        total = int(a.get("limit", a["minutes"] * 60) // 60)
        if not messagebox.askyesno(t("使用額度重置券"),
                                   t("「{target}」今天的額度重新給一次：再用 {total} 分鐘才會封鎖。\n\n"
                                     "會用掉 1 張額度重置券（本週剩 {left} 張，用完只能學習換時間）。確定嗎？",
                                     target=a['target'], total=total, left=left), parent=self):
            return
        r = self._call({"cmd": "use_allowance_token", "kind": a["kind"], "target": a["target"]})
        if r:
            self.app.render()
            messagebox.showinfo(t("額度重置券"), t("已重置「{target}」。本週剩 {left} 張額度重置券。",
                                                  target=a['target'], left=r.get('allowance_tokens_left', 0)),
                                parent=self)

    def delete_selected(self):
        a = self._selected()
        if not a:
            return
        if messagebox.askyesno(t("刪除額度"), t("從方案「{plan}」刪除「{item}」？\n\n刪除屬於放寬：{when}。",
                                               plan=self.edit_name(), item=describe_allowance(a),
                                               when=self.when_text(tighter=False)), parent=self):
            self._send([x for x in self._current() if (x["kind"], x["target"]) != (a["kind"], a["target"])],
                       t("刪除 {target}", target=a['target']))

    def add_dialog(self):
        self._dialog(None)

    def _dialog(self, existing: dict | None):
        win = tk.Toplevel(self)
        win.title(t("修改額度") if existing else t("新增額度"))
        win.transient(self.winfo_toplevel())
        win.grab_set()
        win.resizable(False, False)
        kind = tk.StringVar(value=existing["kind"] if existing else "site")
        target = tk.StringVar(value=existing["target"] if existing else "")
        minutes = tk.StringVar(value=str(existing["minutes"]) if existing else "30")

        ttk.Label(win, text=t("方案：{plan}", plan=self.edit_name()), foreground=MUTED).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 0))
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
        ttk.Label(win, text=t("每天最多（分鐘）"), font=(FONT, 10, "bold")).grid(row=6, column=0, sticky="w", padx=16, pady=(12, 4))
        ttk.Spinbox(win, from_=1, to=1440, width=6, textvariable=minutes).grid(row=7, column=0, sticky="w", padx=16)

        def save():
            try:
                m = int(minutes.get())
            except ValueError:
                messagebox.showwarning(t("每日額度"), t("分鐘數請輸入整數"), parent=win)
                return
            tgt = target.get().strip()
            if not tgt:
                messagebox.showwarning(t("每日額度"), t("請輸入網站或程式"), parent=win)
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
            if not messagebox.askyesno(t("確認"), t("方案「{plan}」：{summary}\n\n{when}。確定嗎？",
                                                   plan=self.edit_name(), summary=summary, when=when), parent=win):
                return
            win.destroy()
            self._send(items, summary)
        bf = ttk.Frame(win)
        bf.grid(row=8, column=0, sticky="e", padx=16, pady=14)
        ttk.Button(bf, text=t("取消"), command=win.destroy).pack(side="right")
        ttk.Button(bf, text=t("儲存"), command=save).pack(side="right", padx=6)

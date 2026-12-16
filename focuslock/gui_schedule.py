"""FocusLock 介面的「定時封鎖」分頁：每週固定時段，或特定日期（可以一次選好幾天）自動封鎖。

新增 / 刪除只會改「草稿」，要按「儲存變更」並在確認視窗按「確定」才會真的送給引擎，避免誤觸。
每個定時可以選要套用哪一份封鎖清單。
"""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox, ttk

from focuslock import i18n
from focuslock.core import WEEKDAY_NAMES, describe_schedule, display_name
from focuslock.i18n import t

FONT = "Microsoft JhengHei UI"
MUTED = "#6a6f76"
WARN = "#b03000"
WEEKDAYS_EN = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def wd(i: int) -> str:
    """星期幾的簡稱（依目前語言）。"""
    return WEEKDAYS_EN[i] if i18n.LANG == "en" else WEEKDAY_NAMES[i]


def _ended(sc: dict) -> bool:
    """特定日期的時段是不是已經結束了。"""
    from focuslock.core import oneoff_end
    return oneoff_end(sc) <= time.time()


def key(sc: dict) -> tuple:
    return (sc.get("date") or tuple(sc.get("days", [])), sc["start"], sc["end"], sc.get("list", "default"))


class ScheduleTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master)
        self.app = app                  # 用 app.call() 和引擎溝通、app.lists() 取得清單
        self.saved: list[dict] = []     # 引擎目前的定時
        self.new: list[dict] = []       # 草稿：要新增的
        self.removed: set[tuple] = set()  # 草稿：要刪除的（已儲存的定時）
        self.status: dict = {}
        self._last_seen = None
        self._build()

    @property
    def dirty(self) -> bool:
        return bool(self.new or self.removed)

    def _lname(self, sc: dict) -> str:
        lst = next((x for x in self.status.get("lists", []) if x["id"] == sc.get("list", "default")), None)
        return display_name(lst["name"]) if lst else t("（已刪除的清單）")

    # ------------------------------------------------------------ 版面
    def _build(self):
        ttk.Label(self, text=t("定時封鎖：每週固定時段或特定日期"), font=(FONT, 12, "bold")).pack(anchor="w", padx=12, pady=(12, 0))
        ttk.Label(self, foreground=MUTED, justify="left", wraplength=660,
                  text=t("時間一到，就會自動封鎖選定清單中的網站、程式與關鍵字，和倒數封鎖一樣不能提前關閉。\n"
                         "特定日期的預定儲存後，要用解鎖券（每週 3 張）才能取消或改時間，結束後自動消失。\n"
                         "新增或刪除後要按「儲存變更」才會生效；鎖定中的清單，它的定時不能刪除。")
                  ).pack(anchor="w", padx=12)

        box = ttk.Frame(self)
        box.pack(fill="both", expand=True, padx=12, pady=10)
        self.tree = ttk.Treeview(box, columns=("when", "list", "state"), show="headings", height=8,
                                 selectmode="browse")
        for col, text, width, anchor in (("when", "時段", 250, "w"), ("list", "清單", 140, "w"),
                                         ("state", "狀態", 170, "center")):
            self.tree.heading(col, text=t(text))
            self.tree.column(col, width=width, anchor=anchor)
        self.tree.tag_configure("new", foreground="#2a7a2a")
        self.tree.tag_configure("removed", foreground="#9a9a9a")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())

        row1 = ttk.Frame(self)
        row1.pack(fill="x", padx=12)
        ttk.Button(row1, text=t("新增定時…"), command=self.add_dialog).pack(side="left")
        self.btn_del = ttk.Button(row1, text=t("刪除選取"), command=self.toggle_delete)
        self.btn_del.pack(side="left", padx=6)
        self.lbl_next = ttk.Label(row1, text="", foreground=MUTED)
        self.lbl_next.pack(side="right")
        self.lbl_unlock = ttk.Label(row1, text="", foreground=MUTED)
        self.lbl_unlock.pack(side="right", padx=(0, 16))

        row2 = ttk.Frame(self)
        row2.pack(fill="x", padx=12, pady=(10, 12))
        self.lbl_hint = ttk.Label(row2, text="", foreground=WARN)
        self.lbl_hint.pack(side="left")
        self.btn_save = ttk.Button(row2, text=t("儲存變更"), command=self.save)
        self.btn_save.pack(side="right")
        self.btn_discard = ttk.Button(row2, text=t("捨棄變更"), command=self.discard)
        self.btn_discard.pack(side="right", padx=6)
        self._update_buttons()

    # ------------------------------------------------------------ 狀態
    def update_status(self, st: dict):
        self.status = st
        saved = st.get("schedules", [])
        seen = (st.get("reasons"), [(x["id"], x["name"], x.get("locked")) for x in st.get("lists", [])])
        if saved != self.saved:
            self.saved = saved
            # 草稿裡要刪的如果已經不存在就拿掉；要新增的如果已經存在也拿掉
            keys = {key(s) for s in saved}
            self.removed &= keys
            self.new = [s for s in self.new if key(s) not in keys]
            self._refresh_rows()
        elif seen != self._last_seen:
            self._refresh_rows()
        self._last_seen = seen
        # 舊版引擎沒有解鎖券：不要顯示成 0/3 讓人誤會
        self.lbl_unlock.config(text=t("解鎖券 {left}/{total}", left=st["unlock_tokens_left"],
                                 total=st.get("unlock_tokens_per_week", 3))
                               if "unlock_tokens_left" in st else "")
        nxt = st.get("next_schedule_wall", 0)
        if nxt:
            lt = time.localtime(nxt)
            self.lbl_next.config(text=t("下一次：{date}（{wd}）{time}", date=time.strftime("%m/%d", lt),
                                        wd=wd(lt.tm_wday), time=time.strftime("%H:%M", lt)))
        else:
            self.lbl_next.config(text=t("還沒有定時") if not saved else "")
        self._update_buttons()

    def _refresh_rows(self):
        sel = self.tree.selection()
        reasons = self.status.get("reasons", [])
        self.tree.delete(*self.tree.get_children())
        for i, sc in enumerate(self.saved):
            d, ln = describe_schedule(sc), self._lname(sc)
            if key(sc) in self.removed:
                self.tree.insert("", "end", iid=f"s{i}", values=(d, ln, t("－ 將刪除（未儲存）")), tags=("removed",))
            else:
                # reasons 由 core 產生（可能已翻譯）：只要同時含有時段描述、並以清單名稱結尾就算進行中
                running = any(d in r and r.endswith(ln) for r in reasons)
                self.tree.insert("", "end", iid=f"s{i}", values=(d, ln, t("🔒 進行中") if running else ""))
        for j, sc in enumerate(self.new):
            self.tree.insert("", "end", iid=f"n{j}", values=(describe_schedule(sc), self._lname(sc),
                                                              t("＋ 新增（未儲存）")), tags=("new",))
        if sel and self.tree.exists(sel[0]):
            self.tree.selection_set(sel)

    def _selected(self):
        sel = self.tree.selection()
        if not sel:
            return None, None
        return sel[0][0], int(sel[0][1:])

    def _list_locked(self, list_id: str) -> bool:
        lst = next((x for x in self.status.get("lists", []) if x["id"] == list_id), None)
        return bool(lst and lst.get("locked"))

    def _update_buttons(self):
        kind, idx = self._selected()
        if kind == "n":
            self.btn_del.config(text=t("移除這筆新增"))
            self.btn_del.state(["!disabled"])
        elif kind == "s" and idx < len(self.saved) and self._reserved(self.saved[idx]):
            sc = self.saved[idx]
            running = self._running(sc)
            self.btn_del.config(text=t("進行中（只能用重置券）") if running else t("用解鎖券取消…"))
            self.btn_del.state(["disabled"] if running else ["!disabled"])
        elif kind == "s" and idx < len(self.saved):
            sc = self.saved[idx]
            marked = key(sc) in self.removed
            self.btn_del.config(text=t("取消刪除") if marked else t("刪除選取"))
            self.btn_del.state(["disabled"] if (self._list_locked(sc["list"]) and not marked) else ["!disabled"])
        else:
            self.btn_del.config(text=t("刪除選取"))
            self.btn_del.state(["disabled"])
        for b in (self.btn_save, self.btn_discard):
            b.state(["!disabled"] if self.dirty else ["disabled"])
        if self.dirty:
            self.lbl_hint.config(text=t("有 {n} 項變更還沒儲存", n=len(self.new) + len(self.removed)))
        elif kind == "s" and idx < len(self.saved) and self._list_locked(self.saved[idx]["list"]):
            self.lbl_hint.config(text=t("這份清單鎖定中：它的定時不能刪除。"))
        else:
            self.lbl_hint.config(text="")

    # ------------------------------------------------------------ 草稿操作
    @staticmethod
    def _reserved(sc: dict) -> bool:
        """特定日期、還沒結束的預定（取消要用解鎖券）。"""
        return bool(sc.get("date")) and not _ended(sc)

    @staticmethod
    def _running(sc: dict) -> bool:
        from focuslock.core import oneoff_window
        st, en = oneoff_window(sc)
        return st <= time.time() < en

    def cancel_with_token(self, sc: dict):
        st = self.status
        left = st.get("unlock_tokens_left", 0)
        d = describe_schedule(sc)
        if left <= 0:
            messagebox.showinfo(t("解鎖券"), t("本週的解鎖券用完了（下週一補充）。\n\n「{d}」會照計畫封鎖。", d=d),
                                parent=self)
            return
        if not messagebox.askyesno(t("用解鎖券取消預定"),
                                   t("取消預定封鎖「{d}」（{list}）？\n\n"
                                     "會用掉 1 張解鎖券（本週剩 {left} 張）。\n"
                                     "想改時間的話，取消後再新增新的時段就好（新增不用券）。",
                                     d=d, list=self._lname(sc), left=left), parent=self):
            return
        r = self.app.call({"cmd": "cancel_reservation", "schedule": sc})
        if not (r and r.get("ok")):
            return
        self.update_status(r)
        if messagebox.askyesno(t("解鎖券"), t("已取消「{d}」，本週剩 {left} 張解鎖券。\n\n要幫這一天排新的時間嗎？",
                                             d=d, left=r.get("unlock_tokens_left", 0)), parent=self):
            self.add_dialog(preset=sc)

    def toggle_delete(self):
        kind, idx = self._selected()
        if kind == "s" and idx < len(self.saved) and self._reserved(self.saved[idx]):
            if not self._running(self.saved[idx]):
                self.cancel_with_token(self.saved[idx])
            return
        if kind == "n":
            self.new.pop(idx)
        elif kind == "s":
            sc = self.saved[idx]
            k = key(sc)
            if k in self.removed:
                self.removed.discard(k)
            elif not self._list_locked(sc["list"]):
                self.removed.add(k)
        self._refresh_rows()
        self._update_buttons()

    def discard(self):
        if self.dirty and messagebox.askyesno(t("捨棄變更"), t("要捨棄所有還沒儲存的變更嗎？"), parent=self):
            self.new, self.removed = [], set()
            self._refresh_rows()
            self._update_buttons()

    def save(self) -> bool:
        if not self.dirty:
            return True
        lines = []
        if self.new:
            lines.append(t("新增："))
            lines += [t("　＋ {when}（{list}）", when=describe_schedule(s), list=self._lname(s)) for s in self.new]
        if self.removed:
            lines.append(t("刪除："))
            lines += [t("　－ {when}（{list}）", when=describe_schedule(s), list=self._lname(s))
                      for s in self.saved if key(s) in self.removed]
        lines += ["", t("儲存後，時間一到就會自動封鎖，期間無法關閉（只能用重置券）。")]
        if any(s.get("date") for s in self.new):
            lines.append(t("特定日期的預定儲存後，要用解鎖券才能取消或改時間。"))
        lines.append(t("鎖定中的清單不能刪除定時。確定要儲存嗎？"))
        if not messagebox.askyesno(t("確認儲存定時封鎖"), "\n".join(lines), parent=self):
            return False
        final = [s for s in self.saved if key(s) not in self.removed] + self.new
        r = self.app.call({"cmd": "set_schedules", "schedules": final})
        if r and r.get("ok"):
            self.new, self.removed = [], set()
            self.update_status(r)
            messagebox.showinfo(t("定時封鎖"), t("已儲存。"), parent=self)
            return True
        return False

    def add_dialog(self, preset: dict | None = None):
        """preset：用解鎖券取消後「改時間」時，預先選好那一天、原本的時間和清單。"""
        lists = self.status.get("lists", [])
        if not lists:
            return
        win = tk.Toplevel(self)
        win.title(t("新增定時"))
        win.transient(self.winfo_toplevel())
        win.grab_set()
        win.resizable(False, False)

        ttk.Label(win, text=t("封鎖哪一份清單"), font=(FONT, 10, "bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 4))
        cmb = ttk.Combobox(win, state="readonly", values=[x["name"] for x in lists], width=24)
        want = preset["list"] if preset else getattr(self.app, "cur_list", "")
        cur = next((x for x in lists if x["id"] == want), lists[0])
        cmb.set(cur["name"])
        cmb.grid(row=1, column=0, sticky="w", padx=16)

        head = ttk.Frame(win)
        head.grid(row=2, column=0, sticky="w", padx=16, pady=(14, 4))
        ttk.Label(head, text=t("哪幾天"), font=(FONT, 10, "bold")).pack(side="left", padx=(0, 12))
        mode = tk.StringVar(value="weekly")
        for text, val in (("每週固定", "weekly"), ("特定日期（可複選）", "dates")):
            ttk.Radiobutton(head, text=t(text), value=val, variable=mode, command=lambda: switch()).pack(side="left", padx=(0, 10))

        # 每週固定
        weekly = ttk.Frame(win)
        days_f = ttk.Frame(weekly)
        days_f.pack(anchor="w")
        day_vars = [tk.BooleanVar(value=i < 5) for i in range(7)]
        for i, v in enumerate(day_vars):
            ttk.Checkbutton(days_f, text=wd(i), variable=v, command=lambda: preview()).pack(side="left", padx=(0, 6))
        quick = ttk.Frame(weekly)
        quick.pack(anchor="w", pady=(4, 0))

        def set_days(idx):
            for i, v in enumerate(day_vars):
                v.set(i in idx)
            preview()
        for label, idx in (("平日", range(5)), ("週末", (5, 6)), ("每天", range(7))):
            ttk.Button(quick, text=t(label), width=-6, command=lambda idx=idx: set_days(set(idx))).pack(side="left", padx=(0, 6))

        # 特定日期：從這週一開始的 5 週月曆，今天以前不能選
        from datetime import date, timedelta
        dates = ttk.Frame(win)
        today = date.today()
        first = today - timedelta(days=today.weekday())
        date_vars: dict = {}
        for c in range(7):
            ttk.Label(dates, text=wd(c), foreground=MUTED).grid(row=0, column=c, padx=2)
        for i in range(35):
            d = first + timedelta(days=i)
            v = tk.BooleanVar(value=False)
            label = f"{d.month}/{d.day}" + (t(" 今天") if d == today else "")
            cb = ttk.Checkbutton(dates, text=label, variable=v, command=lambda: preview(), width=-9)
            cb.grid(row=1 + i // 7, column=i % 7, sticky="w", padx=2, pady=1)
            if d < today:
                cb.state(["disabled"])
            else:
                date_vars[d] = v

        def switch():
            weekly.grid_forget()
            dates.grid_forget()
            (weekly if mode.get() == "weekly" else dates).grid(row=3, column=0, rowspan=2, sticky="w", padx=16)
            preview()

        ttk.Label(win, text=t("時間"), font=(FONT, 10, "bold")).grid(row=5, column=0, sticky="w", padx=16, pady=(14, 4))
        tf = ttk.Frame(win)
        tf.grid(row=6, column=0, sticky="w", padx=16)
        t0 = (preset["start"].split(":") + preset["end"].split(":")) if preset else ("09", "00", "16", "00")
        sh, sm, eh, em = (tk.StringVar(value=v) for v in t0)

        def spin(var, top):
            return ttk.Spinbox(tf, from_=0, to=top, width=3, textvariable=var, format="%02.0f",
                               wrap=True, command=lambda: preview())
        spin(sh, 23).pack(side="left"); ttk.Label(tf, text=":").pack(side="left"); spin(sm, 59).pack(side="left")
        ttk.Label(tf, text=t("  到  ")).pack(side="left")
        spin(eh, 23).pack(side="left"); ttk.Label(tf, text=":").pack(side="left"); spin(em, 59).pack(side="left")

        lbl_prev = ttk.Label(win, text="", foreground=MUTED)
        lbl_prev.grid(row=7, column=0, sticky="w", padx=16, pady=(12, 0))
        ttk.Label(win, text=t("按「加入」只會加到清單，還要按「儲存變更」才會生效。"), foreground=MUTED).grid(
            row=8, column=0, sticky="w", padx=16, pady=(4, 0))

        def build():
            """回傳要新增的定時（list）；時間格式不對回 None。特定日期：每個勾選的日期一筆。"""
            try:
                h1, m1, h2, m2 = int(sh.get()), int(sm.get()), int(eh.get()), int(em.get())
            except ValueError:
                return None
            if not (0 <= h1 <= 23 and 0 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59):
                return None
            lst = next((x for x in lists if x["name"] == cmb.get()), lists[0])
            base = {"start": f"{h1:02d}:{m1:02d}", "end": f"{h2:02d}:{m2:02d}", "list": lst["id"]}
            if mode.get() == "weekly":
                return [dict(base, days=[i for i, v in enumerate(day_vars) if v.get()])]
            return [dict(base, date=d.isoformat()) for d, v in sorted(date_vars.items()) if v.get()]

        def problem(scs):
            if scs is None:
                return t("時間請輸入 00:00～23:59")
            if not scs or (mode.get() == "weekly" and not scs[0]["days"]):
                return t("請至少選一天")
            if scs[0]["start"] == scs[0]["end"]:
                return t("開始和結束時間不能一樣")
            have = {key(s) for s in self.saved + self.new}
            dup = [s for s in scs if key(s) in have]
            if dup:
                return t("清單裡已經有這個時段了：") + t("、").join(describe_schedule(s) for s in dup[:3])
            past = [s for s in scs if s.get("date") and _ended(s)]
            if past:
                return t("這個時段今天已經過了：") + describe_schedule(past[0])
            return ""

        def preview():
            scs = build()
            p = problem(scs)
            if p:
                lbl_prev.config(text=p, foreground=WARN)
                return
            if len(scs) == 1:
                txt = t("將會在：{when} 自動封鎖「{list}」", when=describe_schedule(scs[0]), list=cmb.get())
            else:
                txt = t("將會在 {n} 天的 {start}–{end} 自動封鎖「{list}」：", n=len(scs), start=scs[0]["start"],
                        end=scs[0]["end"], list=cmb.get()) + \
                      t("、").join(describe_schedule(s).split(" ")[0] for s in scs[:6]) + ("…" if len(scs) > 6 else "")
            lbl_prev.config(text=txt, foreground=MUTED)
        for var in (sh, sm, eh, em):
            var.trace_add("write", lambda *a: preview())
        cmb.bind("<<ComboboxSelected>>", lambda e: preview())
        lbl_prev.config(wraplength=520, justify="left")
        if preset and preset.get("date"):
            mode.set("dates")
            for d, v in date_vars.items():
                v.set(d.isoformat() == preset["date"])
        switch()

        def add():
            scs = build()
            p = problem(scs)
            if p:
                messagebox.showwarning(t("新增定時"), p, parent=win)
                return
            self.new.extend(scs)
            self._refresh_rows()
            self._update_buttons()
            win.destroy()
        bf = ttk.Frame(win)
        bf.grid(row=9, column=0, sticky="e", padx=16, pady=14)
        ttk.Button(bf, text=t("取消"), command=win.destroy).pack(side="right")
        ttk.Button(bf, text=t("加入"), command=add).pack(side="right", padx=6)

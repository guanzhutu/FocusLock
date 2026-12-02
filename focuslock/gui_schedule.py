"""FocusLock 介面的「定時封鎖」分頁：每週固定時段自動封鎖。

新增 / 刪除只會改「草稿」，要按「儲存變更」並在確認視窗按「確定」才會真的送給引擎，避免誤觸。
每個定時可以選要套用哪一份封鎖清單。
"""
from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox, ttk

from focuslock.core import WEEKDAY_NAMES, describe_schedule

FONT = "Microsoft JhengHei UI"
MUTED = "#6a6f76"
WARN = "#b03000"


def key(sc: dict) -> tuple:
    return (tuple(sc["days"]), sc["start"], sc["end"], sc.get("list", "default"))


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
        return lst["name"] if lst else "（已刪除的清單）"

    # ------------------------------------------------------------ 版面
    def _build(self):
        ttk.Label(self, text="每週固定時段自動封鎖", font=(FONT, 12, "bold")).pack(anchor="w", padx=12, pady=(12, 0))
        ttk.Label(self, foreground=MUTED, justify="left", wraplength=660,
                  text="時間一到，就會自動封鎖選定清單中的網站、程式與關鍵字，和倒數封鎖一樣不能提前關閉。\n"
                       "新增或刪除後要按「儲存變更」才會生效。鎖定中的清單，它的定時不能刪除。").pack(anchor="w", padx=12)

        box = ttk.Frame(self)
        box.pack(fill="both", expand=True, padx=12, pady=10)
        self.tree = ttk.Treeview(box, columns=("when", "list", "state"), show="headings", height=8,
                                 selectmode="browse")
        for col, text, width, anchor in (("when", "時段", 250, "w"), ("list", "清單", 140, "w"),
                                         ("state", "狀態", 170, "center")):
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor)
        self.tree.tag_configure("new", foreground="#2a7a2a")
        self.tree.tag_configure("removed", foreground="#9a9a9a")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())

        row1 = ttk.Frame(self)
        row1.pack(fill="x", padx=12)
        ttk.Button(row1, text="新增定時…", command=self.add_dialog).pack(side="left")
        self.btn_del = ttk.Button(row1, text="刪除選取", command=self.toggle_delete)
        self.btn_del.pack(side="left", padx=6)
        self.lbl_next = ttk.Label(row1, text="", foreground=MUTED)
        self.lbl_next.pack(side="right")

        row2 = ttk.Frame(self)
        row2.pack(fill="x", padx=12, pady=(10, 12))
        self.lbl_hint = ttk.Label(row2, text="", foreground=WARN)
        self.lbl_hint.pack(side="left")
        self.btn_save = ttk.Button(row2, text="儲存變更", command=self.save)
        self.btn_save.pack(side="right")
        self.btn_discard = ttk.Button(row2, text="捨棄變更", command=self.discard)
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
        nxt = st.get("next_schedule_wall", 0)
        if nxt:
            t = time.localtime(nxt)
            self.lbl_next.config(text=f"下一次：{time.strftime('%m/%d', t)}（{WEEKDAY_NAMES[t.tm_wday]}）"
                                      f"{time.strftime('%H:%M', t)}")
        else:
            self.lbl_next.config(text="還沒有定時" if not saved else "")
        self._update_buttons()

    def _refresh_rows(self):
        sel = self.tree.selection()
        active = [r for r in self.status.get("reasons", []) if r.startswith("定時 ")]
        self.tree.delete(*self.tree.get_children())
        for i, sc in enumerate(self.saved):
            d, ln = describe_schedule(sc), self._lname(sc)
            if key(sc) in self.removed:
                self.tree.insert("", "end", iid=f"s{i}", values=(d, ln, "－ 將刪除（未儲存）"), tags=("removed",))
            else:
                running = f"定時 {d}：{ln}" in active
                self.tree.insert("", "end", iid=f"s{i}", values=(d, ln, "🔒 進行中" if running else ""))
        for j, sc in enumerate(self.new):
            self.tree.insert("", "end", iid=f"n{j}", values=(describe_schedule(sc), self._lname(sc),
                                                              "＋ 新增（未儲存）"), tags=("new",))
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
            self.btn_del.config(text="移除這筆新增")
            self.btn_del.state(["!disabled"])
        elif kind == "s" and idx < len(self.saved):
            sc = self.saved[idx]
            marked = key(sc) in self.removed
            self.btn_del.config(text="取消刪除" if marked else "刪除選取")
            self.btn_del.state(["disabled"] if (self._list_locked(sc["list"]) and not marked) else ["!disabled"])
        else:
            self.btn_del.config(text="刪除選取")
            self.btn_del.state(["disabled"])
        for b in (self.btn_save, self.btn_discard):
            b.state(["!disabled"] if self.dirty else ["disabled"])
        if self.dirty:
            self.lbl_hint.config(text=f"有 {len(self.new) + len(self.removed)} 項變更還沒儲存")
        elif kind == "s" and idx < len(self.saved) and self._list_locked(self.saved[idx]["list"]):
            self.lbl_hint.config(text="這份清單鎖定中：它的定時不能刪除。")
        else:
            self.lbl_hint.config(text="")

    # ------------------------------------------------------------ 草稿操作
    def toggle_delete(self):
        kind, idx = self._selected()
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
        if self.dirty and messagebox.askyesno("捨棄變更", "要捨棄所有還沒儲存的變更嗎？", parent=self):
            self.new, self.removed = [], set()
            self._refresh_rows()
            self._update_buttons()

    def save(self) -> bool:
        if not self.dirty:
            return True
        lines = []
        if self.new:
            lines.append("新增：")
            lines += [f"　＋ {describe_schedule(s)}（{self._lname(s)}）" for s in self.new]
        if self.removed:
            lines.append("刪除：")
            lines += [f"　－ {describe_schedule(s)}（{self._lname(s)}）" for s in self.saved if key(s) in self.removed]
        lines += ["", "儲存後，時間一到就會自動封鎖，期間無法關閉（只能用重置券）。",
                  "鎖定中的清單不能刪除定時。確定要儲存嗎？"]
        if not messagebox.askyesno("確認儲存定時封鎖", "\n".join(lines), parent=self):
            return False
        final = [s for s in self.saved if key(s) not in self.removed] + self.new
        r = self.app.call({"cmd": "set_schedules", "schedules": final})
        if r and r.get("ok"):
            self.new, self.removed = [], set()
            self.update_status(r)
            messagebox.showinfo("定時封鎖", "已儲存。", parent=self)
            return True
        return False

    def add_dialog(self):
        lists = self.status.get("lists", [])
        if not lists:
            return
        win = tk.Toplevel(self)
        win.title("新增定時")
        win.transient(self.winfo_toplevel())
        win.grab_set()
        win.resizable(False, False)

        ttk.Label(win, text="封鎖哪一份清單", font=(FONT, 10, "bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 4))
        cmb = ttk.Combobox(win, state="readonly", values=[x["name"] for x in lists], width=24)
        cur = next((x for x in lists if x["id"] == getattr(self.app, "cur_list", "")), lists[0])
        cmb.set(cur["name"])
        cmb.grid(row=1, column=0, sticky="w", padx=16)

        ttk.Label(win, text="哪幾天", font=(FONT, 10, "bold")).grid(row=2, column=0, sticky="w", padx=16, pady=(14, 4))
        days_f = ttk.Frame(win)
        days_f.grid(row=3, column=0, sticky="w", padx=16)
        day_vars = [tk.BooleanVar(value=i < 5) for i in range(7)]
        for i, v in enumerate(day_vars):
            ttk.Checkbutton(days_f, text=WEEKDAY_NAMES[i], variable=v, command=lambda: preview()).pack(side="left", padx=(0, 6))
        quick = ttk.Frame(win)
        quick.grid(row=4, column=0, sticky="w", padx=16, pady=(4, 0))

        def set_days(idx):
            for i, v in enumerate(day_vars):
                v.set(i in idx)
            preview()
        for label, idx in (("平日", range(5)), ("週末", (5, 6)), ("每天", range(7))):
            ttk.Button(quick, text=label, width=6, command=lambda idx=idx: set_days(set(idx))).pack(side="left", padx=(0, 6))

        ttk.Label(win, text="時間", font=(FONT, 10, "bold")).grid(row=5, column=0, sticky="w", padx=16, pady=(14, 4))
        tf = ttk.Frame(win)
        tf.grid(row=6, column=0, sticky="w", padx=16)
        sh, sm, eh, em = (tk.StringVar(value=v) for v in ("09", "00", "16", "00"))

        def spin(var, top):
            return ttk.Spinbox(tf, from_=0, to=top, width=3, textvariable=var, format="%02.0f",
                               wrap=True, command=lambda: preview())
        spin(sh, 23).pack(side="left"); ttk.Label(tf, text=":").pack(side="left"); spin(sm, 59).pack(side="left")
        ttk.Label(tf, text="  到  ").pack(side="left")
        spin(eh, 23).pack(side="left"); ttk.Label(tf, text=":").pack(side="left"); spin(em, 59).pack(side="left")

        lbl_prev = ttk.Label(win, text="", foreground=MUTED)
        lbl_prev.grid(row=7, column=0, sticky="w", padx=16, pady=(12, 0))
        ttk.Label(win, text="按「加入」只會加到清單，還要按「儲存變更」才會生效。", foreground=MUTED).grid(
            row=8, column=0, sticky="w", padx=16, pady=(4, 0))

        def build():
            try:
                h1, m1, h2, m2 = int(sh.get()), int(sm.get()), int(eh.get()), int(em.get())
            except ValueError:
                return None
            if not (0 <= h1 <= 23 and 0 <= h2 <= 23 and 0 <= m1 <= 59 and 0 <= m2 <= 59):
                return None
            lst = next((x for x in lists if x["name"] == cmb.get()), lists[0])
            return {"days": [i for i, v in enumerate(day_vars) if v.get()],
                    "start": f"{h1:02d}:{m1:02d}", "end": f"{h2:02d}:{m2:02d}", "list": lst["id"]}

        def problem(sc):
            if not sc:
                return "時間請輸入 00:00～23:59"
            if not sc["days"]:
                return "請至少選一天"
            if sc["start"] == sc["end"]:
                return "開始和結束時間不能一樣"
            if key(sc) in {key(s) for s in self.saved + self.new}:
                return "清單裡已經有這個時段了"
            return ""

        def preview():
            sc = build()
            p = problem(sc)
            lbl_prev.config(text=p or f"將會在：{describe_schedule(sc)} 自動封鎖「{cmb.get()}」",
                            foreground=WARN if p else MUTED)
        for var in (sh, sm, eh, em):
            var.trace_add("write", lambda *a: preview())
        cmb.bind("<<ComboboxSelected>>", lambda e: preview())
        preview()

        def add():
            sc = build()
            p = problem(sc)
            if p:
                messagebox.showwarning("新增定時", p, parent=win)
                return
            self.new.append(sc)
            self._refresh_rows()
            self._update_buttons()
            win.destroy()
        bf = ttk.Frame(win)
        bf.grid(row=9, column=0, sticky="e", padx=16, pady=14)
        ttk.Button(bf, text="取消", command=win.destroy).pack(side="right")
        ttk.Button(bf, text="加入", command=add).pack(side="right", padx=6)

"""「從使用時間推薦」視窗：列出最近 7 天最常用、還沒被限制的網站 / 程式，一鍵加入封鎖清單或設定每日額度。"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from focuslock import recommend as R

FONT = "Microsoft JhengHei UI"
MUTED = "#6a6f76"
ACTIONS = {"none": "不處理", "block": "加入封鎖清單", "allowance": "每日額度"}
ACTION_KEYS = {v: k for k, v in ACTIONS.items()}


def hm(sec: float) -> str:
    m = int(sec // 60)
    return f"{m // 60} 小時 {m % 60} 分" if m >= 60 else f"{m} 分"


class RecommendDialog(tk.Toplevel):
    def __init__(self, app, days: int = 7):
        from focuslock.gui_picker import Scrollable
        super().__init__(app)
        self.app = app
        self.title("從使用時間推薦")
        self.geometry("760x620")
        self.transient(app)
        self.grab_set()
        st = app.status or {}
        lists = st.get("lists", [])
        self.lists = lists
        summary = R.summarize(days)
        rows = R.build(summary,
                       blocked_sites=[s for x in lists for s in x["sites"]],
                       blocked_apps=[a for x in lists for a in x["apps"]],
                       allowances=st.get("allowances", []), exceptions=st.get("exceptions", []))

        head = (f"根據最近 {days} 天的使用時間（有紀錄的 {summary['days']} 天平均）。"
                "常見的分心網站 / 程式預設建議「每日額度」（約目前平均的一半），其他預設「不處理」，可以自己改。")
        ttk.Label(self, text=head, foreground=MUTED, wraplength=730, justify="left").pack(anchor="w", padx=12, pady=(10, 4))
        if not rows:
            ttk.Label(self, text="還沒有足夠的使用紀錄（每天至少 5 分鐘的項目才會列出）。過幾天再來看看！",
                      font=(FONT, 11)).pack(pady=40)
            ttk.Button(self, text="關閉", command=self.destroy).pack()
            return

        sc = Scrollable(self)
        sc.pack(fill="both", expand=True, padx=6)
        g = sc.inner
        for c, (text, w) in enumerate((("網站 / 程式", 26), ("平均每天", 12), ("建議", 14), ("每日額度", 12))):
            ttk.Label(g, text=text, font=(FONT, 10, "bold"), width=w).grid(row=0, column=c, sticky="w", padx=6, pady=(2, 4))
        self.items = []
        for i, r in enumerate(rows, start=1):
            kind = "網站" if r["kind"] == "site" else "程式"
            name = r["label"] if r["label"] == r["target"] else f"{r['label']}（{r['target']}）"
            fg = MUTED if r["status"] else ("#1f2328" if r["known"] else "#444")
            ttk.Label(g, text=f"{'★ ' if r['known'] else ''}{name}", foreground=fg).grid(row=i, column=0, sticky="w", padx=6)
            ttk.Label(g, text=hm(r["avg"]), foreground=fg).grid(row=i, column=1, sticky="w", padx=6)
            if r["status"]:
                ttk.Label(g, text=f"（{r['status']}）", foreground=MUTED).grid(row=i, column=2, sticky="w", padx=6)
                continue
            act = tk.StringVar(value=ACTIONS[r["suggest"]])
            mins = tk.StringVar(value=str(r["minutes"]))
            cmb = ttk.Combobox(g, state="readonly", values=list(ACTIONS.values()), textvariable=act, width=12)
            cmb.grid(row=i, column=2, sticky="w", padx=6, pady=1)
            cell = ttk.Frame(g)
            cell.grid(row=i, column=3, sticky="w", padx=6)
            sp = ttk.Spinbox(cell, from_=1, to=1440, width=5, textvariable=mins)
            sp.pack(side="left")
            ttk.Label(cell, text="分").pack(side="left", padx=(2, 0))

            def sync(_=None, sp=sp, act=act):
                sp.state(["!disabled"] if act.get() == ACTIONS["allowance"] else ["disabled"])
            cmb.bind("<<ComboboxSelected>>", sync)
            sync()
            self.items.append((r, kind, act, mins))

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=10)
        ttk.Label(bar, text="加入封鎖的項目放到：").pack(side="left")
        self.cmb_list = ttk.Combobox(bar, state="readonly", width=16, values=[x["name"] for x in lists])
        cur = app.list_by_id(app.cur_list) or (lists[0] if lists else None)
        if cur:
            self.cmb_list.set(cur["name"])
        self.cmb_list.pack(side="left")
        ttk.Label(bar, text="★ = 常見分心", foreground=MUTED).pack(side="left", padx=10)
        ttk.Button(bar, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="套用", command=self.apply).pack(side="right", padx=6)

    def apply(self):
        blocks, allows = [], []
        for r, kind, act, mins in self.items:
            a = ACTION_KEYS[act.get()]
            if a == "block":
                blocks.append(r)
            elif a == "allowance":
                try:
                    m = int(mins.get())
                except ValueError:
                    messagebox.showwarning("推薦", f"{r['label']} 的分鐘數請輸入整數", parent=self)
                    return
                allows.append({"kind": r["kind"], "target": r["target"], "minutes": m})
        if not blocks and not allows:
            messagebox.showinfo("推薦", "沒有選擇要處理的項目", parent=self)
            return
        lst = next((x for x in self.lists if x["name"] == self.cmb_list.get()), None)
        lines = []
        if blocks:
            lines.append(f"加入「{lst['name']}」封鎖清單：" + "、".join(r["target"] for r in blocks))
        if allows:
            tab = self.app.allowance_tab
            lines.append(f"每日額度（加到方案「{tab.edit_name()}」，{tab.when_text(tighter=True)}）："
                         + "、".join(f"{a['target']} {a['minutes']} 分" for a in allows))
        if not messagebox.askyesno("確認套用", "\n\n".join(lines) + "\n\n確定嗎？", parent=self):
            return
        if blocks:
            r = self.app.call({"cmd": "save_list", "id": lst["id"], "name": lst["name"],
                               "sites": lst["sites"] + [b["target"] for b in blocks if b["kind"] == "site"],
                               "apps": lst["apps"] + [b["target"] for b in blocks if b["kind"] == "app"],
                               "keywords": lst["keywords"]})
            if not (r and r.get("ok")):
                return
            if lst["id"] == self.app.cur_list:
                self.app.reload_lists(force=True)
        if allows:
            tab = self.app.allowance_tab
            if not tab.save_items(tab._current() + allows):
                return
        self.app.render()
        messagebox.showinfo("推薦", "已套用。", parent=self)
        self.destroy()

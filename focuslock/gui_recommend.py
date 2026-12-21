"""「從使用時間推薦」視窗：列出最近 7 天最常用、還沒被限制的網站 / 程式，一鍵加入封鎖清單或設定每日額度。"""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from focuslock import recommend as R
from focuslock.i18n import t

FONT = "Microsoft JhengHei UI"
MUTED = "#6a6f76"
ACTIONS = {"none": "不處理", "block": "加入封鎖清單", "allowance": "每日額度"}
ACTION_KEYS = {v: k for k, v in ACTIONS.items()}   # 中文標籤 → 內部 key


def action_keys() -> dict[str, str]:
    """畫面上顯示的（目前語言）標籤 → 內部 key。"""
    return {t(v): k for k, v in ACTIONS.items()}


def hm(sec: float) -> str:
    m = int(sec // 60)
    return t("{h} 小時 {m} 分", h=m // 60, m=m % 60) if m >= 60 else t("{m} 分", m=m)


class RecommendDialog(tk.Toplevel):
    def __init__(self, app, days: int = 7):
        from focuslock.gui_picker import Scrollable
        super().__init__(app)
        self.app = app
        self.title(t("從使用時間推薦"))
        self.geometry("760x620")
        self.transient(app)
        self.grab_set()
        st = app.status or {}
        lists = st.get("lists", [])
        self.lists = lists
        summary = R.summarize(days)
        # 「已有額度」看的是每日額度分頁現在顯示的那一份（勾選的日子的各自額度／共用總額度），和封鎖清單分開判斷
        tab = getattr(app, "allowance_tab", None)
        self.shared = bool(tab and tab.view == "shared")
        try:
            allow_list = tab.viewed_allowances() if tab else st.get("allowances", [])
        except Exception:
            allow_list = st.get("allowances", [])
        rows = R.build(summary,
                       blocked_sites=[s for x in lists for s in x["sites"]],
                       blocked_apps=[a for x in lists for a in x["apps"]],
                       allowances=allow_list, exceptions=st.get("exceptions", []))

        head = t("根據最近 {days} 天的使用時間（有紀錄的 {n} 天平均）。"
                 "全部預設「不處理」，需要限制的再自己改成「加入封鎖清單」或「每日額度」（分鐘數已先填好約目前平均的一半）。",
                 days=days, n=summary["days"])
        ttk.Label(self, text=head, foreground=MUTED, wraplength=730, justify="left").pack(anchor="w", padx=12, pady=(10, 4))
        if not rows:
            ttk.Label(self, text=t("還沒有足夠的使用紀錄（每天至少 5 分鐘的項目才會列出）。過幾天再來看看！"),
                      font=(FONT, 11)).pack(pady=40)
            ttk.Button(self, text=t("關閉"), command=self.destroy).pack()
            return

        sc = Scrollable(self)
        sc.pack(fill="both", expand=True, padx=6)
        g = sc.inner
        for c, (text, w) in enumerate((("網站 / 程式", 26), ("平均每天", 12), ("建議", 14), ("每日額度", 12))):
            ttk.Label(g, text=t(text), font=(FONT, 10, "bold"), width=w).grid(row=0, column=c, sticky="w", padx=6, pady=(2, 4))
        self.items = []
        for i, r in enumerate(rows, start=1):
            kind = "網站" if r["kind"] == "site" else "程式"
            name = r["label"] if r["label"] == r["target"] else t("{label}（{target}）", label=r["label"], target=r["target"])
            # 封鎖清單和每日額度分開（2026-12-20）：已封鎖的還能設額度，已有額度的還能加入封鎖；兩邊都有才整列不能選
            blocked = r.get("blocked", r["status"] == "已封鎖")
            has_allowance = r.get("allowed", r["status"] == "已有額度")
            fg = MUTED if blocked and has_allowance else ("#1f2328" if r["known"] else "#444")
            ttk.Label(g, text=f"{'★ ' if r['known'] else ''}{name}", foreground=fg).grid(row=i, column=0, sticky="w", padx=6)
            ttk.Label(g, text=hm(r["avg"]) + (t("・已封鎖") if blocked and not has_allowance else ""),
                      foreground=fg).grid(row=i, column=1, sticky="w", padx=6)
            if blocked and has_allowance:
                ttk.Label(g, text=t("（已封鎖・已有額度）"), foreground=MUTED).grid(row=i, column=2, columnspan=2, sticky="w", padx=6)
                continue
            act = tk.StringVar(value=t(ACTIONS[r["suggest"]]))
            mins = tk.StringVar(value=str(r["minutes"]))
            choices = [t(ACTIONS["none"])] + ([] if blocked else [t(ACTIONS["block"])]) \
                + ([] if has_allowance else [t(ACTIONS["allowance"])])
            cmb = ttk.Combobox(g, state="readonly", values=choices, textvariable=act, width=12)
            cmb.grid(row=i, column=2, sticky="w", padx=6, pady=1)
            cell = ttk.Frame(g)
            cell.grid(row=i, column=3, sticky="w", padx=6)
            sp = ttk.Spinbox(cell, from_=1, to=1440, width=5, textvariable=mins)
            if has_allowance:
                ttk.Label(cell, text=t("（已有額度）"), foreground=MUTED).pack(side="left")
            else:
                if self.shared:
                    ttk.Label(cell, text=t("（共用）"), foreground=MUTED).pack(side="left")
                else:
                    sp.pack(side="left")
                    ttk.Label(cell, text=t("分")).pack(side="left", padx=(2, 0))

            def sync(_=None, sp=sp, act=act):
                sp.state(["!disabled"] if act.get() == t(ACTIONS["allowance"]) else ["disabled"])
            cmb.bind("<<ComboboxSelected>>", sync)
            sync()
            self.items.append((r, kind, act, mins))

        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=12, pady=10)
        ttk.Label(bar, text=t("加入封鎖的項目放到：")).pack(side="left")
        self.cmb_list = ttk.Combobox(bar, state="readonly", width=16, values=[x["name"] for x in lists])
        cur = app.list_by_id(app.cur_list) or (lists[0] if lists else None)
        if cur:
            self.cmb_list.set(cur["name"])
        self.cmb_list.pack(side="left")
        ttk.Label(bar, text=t("★ = 常見分心"), foreground=MUTED).pack(side="left", padx=10)
        ttk.Button(bar, text=t("取消"), command=self.destroy).pack(side="right")
        ttk.Button(bar, text=t("套用"), command=self.apply).pack(side="right", padx=6)

    def items_rows(self) -> list[dict]:
        return [r for r, _k, _a, _m in self.items]

    def apply(self):
        blocks, allows = [], []
        keys = action_keys()
        for r, kind, act, mins in self.items:
            a = keys.get(act.get()) or ACTION_KEYS.get(act.get(), "none")
            if a == "block":
                blocks.append(r)
            elif a == "allowance" and self.shared:
                allows.append({"kind": r["kind"], "target": r["target"]})
            elif a == "allowance":
                try:
                    m = int(mins.get())
                except ValueError:
                    messagebox.showwarning(t("推薦"), t("{label} 的分鐘數請輸入整數", label=r["label"]), parent=self)
                    return
                allows.append({"kind": r["kind"], "target": r["target"], "minutes": m})
        if not blocks and not allows:
            messagebox.showinfo(t("推薦"), t("沒有選擇要處理的項目"), parent=self)
            return
        lst = next((x for x in self.lists if x["name"] == self.cmb_list.get()), None)
        lines = []
        if blocks:
            lines.append(t("加入「{list}」封鎖清單：", list=lst["name"]) + t("、").join(r["target"] for r in blocks))
            both = [r["target"] for r in blocks if r.get("allowed", r["status"] == "已有額度")]
            if both:
                lines.append(t("（{items} 已有每日額度：額度照樣計算，這份清單封鎖的時段一律封鎖、不看剩多少額度。）",
                               items=t("、").join(both)))
        if allows:
            tab = self.app.allowance_tab
            if self.shared:
                lines.append(t("共用總額度（加到「{plan}」，{when}）：", plan=tab.edit_name(),
                               when=tab.when_text(tighter=True, mode="shared"))
                             + t("、").join(a["target"] for a in allows))
            else:
                lines.append(t("每日額度（加到「{plan}」，{when}）：", plan=tab.edit_name(), when=tab.when_text(tighter=True))
                             + t("、").join(t("{target} {m} 分", target=a["target"], m=a["minutes"]) for a in allows))
            both = [r["target"] for r in self.items_rows() if r.get("blocked") and any(a["target"] == r["target"] for a in allows)]
            if both:
                lines.append(t("（{items} 在封鎖清單裡：清單封鎖的時段一律封鎖；其他時間照額度計算。）",
                               items=t("、").join(both)))
        if not messagebox.askyesno(t("確認套用"), "\n\n".join(lines) + "\n\n" + t("確定嗎？"), parent=self):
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
            if not (tab.save_shared_members(allows) if self.shared else tab.save_items(tab._current() + allows)):
                return
        self.app.render()
        messagebox.showinfo(t("推薦"), t("已套用。"), parent=self)
        self.destroy()

"""勾選式挑選器：常用網站（加進目前的清單）與例外（永遠允許）。可以匯入 .txt（每行一個）。"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from focuslock.catalog import EXCEPTION_PRESETS, SITE_CATEGORIES, all_catalog_sites
from focuslock.core import normalize_exception, normalize_site

FONT = "Microsoft JhengHei UI"
MUTED = "#6a6f76"
WARN = "#b03000"


def read_txt(parent) -> list[str] | None:
    path = filedialog.askopenfilename(parent=parent, title="選擇文字檔（每行一個）",
                                      filetypes=[("文字檔", "*.txt"), ("所有檔案", "*.*")])
    if not path:
        return None
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp950", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        messagebox.showerror("匯入", "看不懂這個檔案的編碼", parent=parent)
        return None
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


class Scrollable(ttk.Frame):
    """可以捲動的框（滑鼠滾輪也能捲）。內容放在 self.inner。"""
    def __init__(self, master):
        super().__init__(master)
        bg = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
        self.canvas = tk.Canvas(self, highlightthickness=0, bg=bg)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width))
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.bind_all("<MouseWheel>", self._wheel, add="+")

    def _wheel(self, e):
        if self.winfo_exists() and str(e.widget).startswith(str(self)):
            self.canvas.yview_scroll(int(-e.delta / 120), "units")


class Picker(tk.Toplevel):
    def __init__(self, app, tab: int = 0):
        super().__init__(app)
        self.app = app
        self.title("選擇常用網站與例外")
        self.geometry("720x640")
        self.transient(app)
        self.grab_set()
        st = app.status or {}
        self.cur = app.list_by_id(app.cur_list) or {"name": "", "locked": False}
        self.locked = bool(self.cur.get("locked"))
        self.enforcing = bool(st.get("enforcing"))
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.sites_tab = ttk.Frame(nb)
        self.exc_tab = ttk.Frame(nb)
        nb.add(self.sites_tab, text=f"  封鎖網站（{self.cur['name']}）  ")
        nb.add(self.exc_tab, text="  例外（永遠允許）  ")
        self._build_sites()
        self._build_exceptions(st.get("exceptions", []))
        nb.select(tab)

    # ------------------------------------------------------------ 封鎖網站
    def _build_sites(self):
        f = self.sites_tab
        current = [s for s in (normalize_site(x) for x in self.app._lines(self.app.txt_sites)) if s]
        self.site_vars: dict[str, tk.BooleanVar] = {}
        self.site_order: list[str] = []
        hint = ("這份清單鎖定中：只能新增，已勾選的不能取消。" if self.locked else
                "勾選要封鎖的網站（含子網域）。按「套用並儲存」後會更新清單；不在目錄裡的可以在下方「其他」或清單文字框加。")
        ttk.Label(f, text=hint, foreground=WARN if self.locked else MUTED, wraplength=680,
                  justify="left").pack(anchor="w", padx=8, pady=(8, 4))
        sc = Scrollable(f)
        sc.pack(fill="both", expand=True, padx=4)
        self.sites_inner = sc.inner
        for cat, items in SITE_CATEGORIES:
            box = ttk.LabelFrame(sc.inner, text=cat)
            box.pack(fill="x", padx=6, pady=4)
            head = ttk.Frame(box)
            head.grid(row=0, column=0, columnspan=3, sticky="w", padx=4)
            ttk.Button(head, text="全選", width=5,
                       command=lambda it=items: self._set_many([d for d, _ in it], True)).pack(side="left")
            ttk.Button(head, text="全不選", width=6,
                       command=lambda it=items: self._set_many([d for d, _ in it], False)).pack(side="left", padx=4)
            for i, (domain, name) in enumerate(items):
                self._add_check(box, domain, f"{name}　{domain}", domain in current, 1 + i // 3, i % 3)
        self.custom_box = ttk.LabelFrame(sc.inner, text="其他（不在目錄中）")
        self.custom_box.pack(fill="x", padx=6, pady=4)
        self.custom_n = 0
        for d in current:
            if d not in all_catalog_sites():
                self._add_custom(d, True)
        if not self.custom_n:
            self.lbl_no_custom = ttk.Label(self.custom_box, text="（沒有）", foreground=MUTED)
            self.lbl_no_custom.grid(row=0, column=0, sticky="w", padx=6)

        bar = ttk.Frame(f)
        bar.pack(fill="x", padx=8, pady=8)
        ttk.Button(bar, text="匯入文字檔…", command=self.import_sites).pack(side="left")
        self.lbl_count = ttk.Label(bar, text="", foreground=MUTED)
        self.lbl_count.pack(side="left", padx=10)
        ttk.Button(bar, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="套用並儲存", command=self.apply_sites).pack(side="right", padx=6)
        self._update_count()

    def _add_check(self, parent, domain, label, checked, row, col):
        var = tk.BooleanVar(value=checked)
        from focuslock.icons import shared
        icons = shared(self, 18)
        cb = ttk.Checkbutton(parent, text=" " + label, variable=var, command=self._update_count, compound="left",
                             image=icons.get("site", domain))
        if not hasattr(self, "_icon_cbs"):
            self._icon_cbs = []
            icons.subscribe(lambda: [c.config(image=icons.get("site", d)) for c, d in self._icon_cbs if c.winfo_exists()])
        self._icon_cbs.append((cb, domain))
        cb.grid(row=row, column=col, sticky="w", padx=6, pady=1)
        if self.locked and checked:
            cb.state(["disabled"])         # 鎖定中：已勾的不能取消
        parent.columnconfigure(col, weight=1, uniform="c")
        self.site_vars[domain] = var
        self.site_order.append(domain)

    def _add_custom(self, domain, checked):
        if domain in self.site_vars:
            self.site_vars[domain].set(True)
            return
        if getattr(self, "lbl_no_custom", None):
            self.lbl_no_custom.destroy()
            self.lbl_no_custom = None
        self._add_check(self.custom_box, domain, domain, checked, self.custom_n // 3, self.custom_n % 3)
        self.custom_n += 1

    def _set_many(self, domains, value):
        for d in domains:
            if not value and self.locked and self.site_vars[d].get():
                continue
            self.site_vars[d].set(value)
        self._update_count()

    def _update_count(self):
        n = sum(v.get() for v in self.site_vars.values())
        self.lbl_count.config(text=f"已勾選 {n} 個網站")

    def import_sites(self):
        lines = read_txt(self)
        if lines is None:
            return
        got = [s for s in (normalize_site(x) for x in lines) if s]
        before = {d for d, v in self.site_vars.items() if v.get()}
        for d in got:
            if d in self.site_vars:
                self.site_vars[d].set(True)
            else:
                self._add_custom(d, True)
        added = len({d for d, v in self.site_vars.items() if v.get()} - before)
        self._update_count()
        messagebox.showinfo("匯入", f"讀到 {len(got)} 個網站，新勾選 {added} 個。\n記得按「套用並儲存」。", parent=self)

    def apply_sites(self):
        chosen = [d for d in self.site_order if self.site_vars[d].get()]
        t = self.app.txt_sites
        t.delete("1.0", "end")
        t.insert("1.0", "\n".join(chosen))
        if self.app.save_lists(quiet=True):
            messagebox.showinfo("FocusLock", f"「{self.cur['name']}」已儲存：{len(chosen)} 個網站。", parent=self)
            self.destroy()

    # ------------------------------------------------------------ 例外
    def _build_exceptions(self, current: list[str]):
        f = self.exc_tab
        hint = ("目前在封鎖中：只能取消勾選（刪除例外），不能新增。" if self.enforcing else
                "勾選的網站永遠不會被封鎖（所有清單、網址關鍵字、每日額度都適用）。例如封鎖 youtube.com，但允許 YouTube Music。")
        ttk.Label(f, text=hint, foreground=WARN if self.enforcing else MUTED, wraplength=680,
                  justify="left").pack(anchor="w", padx=8, pady=(8, 4))
        box = ttk.LabelFrame(f, text="常用例外")
        box.pack(fill="x", padx=8, pady=4)
        self.exc_vars: dict[str, tk.BooleanVar] = {}
        presets = {r for r, _, _ in EXCEPTION_PRESETS}
        for i, (rule, name, desc) in enumerate(EXCEPTION_PRESETS):
            var = tk.BooleanVar(value=rule in current)
            cb = ttk.Checkbutton(box, text=f"{name}（{rule}）", variable=var)
            cb.grid(row=i, column=0, sticky="w", padx=6, pady=1)
            ttk.Label(box, text=desc, foreground=MUTED).grid(row=i, column=1, sticky="w", padx=6)
            if self.enforcing and not var.get():
                cb.state(["disabled"])     # 封鎖中不能新增例外
            self.exc_vars[rule] = var
        ttk.Label(f, text="其他例外（每行一個，例如 docs.google.com 或 discord.com/developers）").pack(
            anchor="w", padx=8, pady=(10, 2))
        self.exc_text = tk.Text(f, height=8, undo=True)
        self.exc_text.pack(fill="both", expand=True, padx=8)
        self.exc_text.insert("1.0", "\n".join(e for e in current if e not in presets))
        bar = ttk.Frame(f)
        bar.pack(fill="x", padx=8, pady=8)
        ttk.Button(bar, text="匯入文字檔…", command=self.import_exceptions).pack(side="left")
        ttk.Button(bar, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="儲存例外", command=self.save_exceptions).pack(side="right", padx=6)

    def import_exceptions(self):
        lines = read_txt(self)
        if lines is None:
            return
        got = [e for e in (normalize_exception(x) for x in lines) if e]
        others = [ln.strip() for ln in self.exc_text.get("1.0", "end").splitlines() if ln.strip()]
        for e in got:
            if e in self.exc_vars:
                self.exc_vars[e].set(True)
            elif e not in others:
                others.append(e)
        self.exc_text.delete("1.0", "end")
        self.exc_text.insert("1.0", "\n".join(others))
        messagebox.showinfo("匯入", f"讀到 {len(got)} 個例外。記得按「儲存例外」。", parent=self)

    def save_exceptions(self):
        items = [r for r, v in self.exc_vars.items() if v.get()]
        items += [ln.strip() for ln in self.exc_text.get("1.0", "end").splitlines() if ln.strip()]
        r = self.app.call({"cmd": "set_exceptions", "items": items})
        if r and r.get("ok"):
            shown = "、".join(r.get("exceptions", [])) or "（無）"
            messagebox.showinfo("FocusLock", f"例外已儲存：{shown}", parent=self)
            self.destroy()

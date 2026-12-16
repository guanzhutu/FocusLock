"""FocusLock 介面的「使用時間」分頁：依網站或程式的每日堆疊柱狀圖、摘要卡片、排行。"""
from __future__ import annotations

import tkinter as tk
from datetime import date, timedelta
from tkinter import ttk

from focuslock import i18n
from focuslock import usage as U
from focuslock.i18n import t
from focuslock.theme import COLORS, FONT, OTHER, PALETTE

WEEKDAYS = "一二三四五六日"
WEEKDAYS_EN = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
RANGES = ["本週", "過去 7 天", "本月", "上個月", "過去 30 天"]   # 內部 key（畫面上用 t() 翻譯）
TOPS = ["前 5 名", "前 10 名"]
REFRESH_MS = 30_000


def range_days(name: str, today: date | None = None) -> list[date]:
    td = today or date.today()
    if name == "本週":
        start = td - timedelta(days=td.weekday())
        return [start + timedelta(days=i) for i in range(7)]
    if name == "過去 7 天":
        return [td - timedelta(days=i) for i in range(6, -1, -1)]
    if name == "本月":
        start = td.replace(day=1)
        return [start + timedelta(days=i) for i in range((td - start).days + 1)]
    if name == "上個月":
        end = td.replace(day=1) - timedelta(days=1)
        start = end.replace(day=1)
        return [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return [td - timedelta(days=i) for i in range(29, -1, -1)]


def fmt_h(sec: float) -> str:
    m = int(sec // 60)
    return t("{h} 小時 {m} 分", h=m // 60, m=m % 60) if m >= 60 else t("{m} 分", m=m)


def wd(i: int) -> str:
    """星期幾的簡稱（依目前語言）。"""
    return WEEKDAYS_EN[i] if i18n.LANG == "en" else WEEKDAYS[i]


def short(name: str, n: int = 22) -> str:
    return name if len(name) <= n else name[: n - 1] + "…"


class UsageTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master)
        self.mode = "sites"
        self.selected: date | None = None      # 點某一天 → 排行只顯示那一天
        self._job = None
        self._build()
        self.after(200, self.refresh)

    # ------------------------------------------------------------ 版面
    def _build(self):
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=14, pady=(12, 6))
        self.btn_sites = ttk.Button(bar, text=t("網站"), command=lambda: self.set_mode("sites"))
        self.btn_apps = ttk.Button(bar, text=t("程式"), command=lambda: self.set_mode("apps"))
        self.btn_sites.pack(side="left")
        self.btn_apps.pack(side="left", padx=(2, 12))
        self.cmb_range = ttk.Combobox(bar, state="readonly", values=[t(r) for r in RANGES], width=12)
        self.cmb_range.current(0)
        self.cmb_range.pack(side="left")
        self.cmb_range.bind("<<ComboboxSelected>>", lambda e: (setattr(self, "selected", None), self.refresh()))
        ttk.Label(bar, text=t("顯示")).pack(side="left", padx=(12, 4))
        self.cmb_top = ttk.Combobox(bar, state="readonly", values=[t(x) for x in TOPS], width=8)
        self.cmb_top.current(0)
        self.cmb_top.pack(side="left")
        self.cmb_top.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        ttk.Button(bar, text=t("重新整理"), command=self.refresh).pack(side="right")

        cards = ttk.Frame(self)
        cards.pack(fill="x", padx=14, pady=4)
        cards.columnconfigure((0, 1, 2), weight=1, uniform="c")
        self.card_vals = []
        for i, title in enumerate(("期間總時間", "每日平均", "最常用")):
            c = ttk.Frame(cards, style="Card.TFrame", padding=(14, 10))
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            ttk.Label(c, text=t(title), style="CardMuted.TLabel").pack(anchor="w")
            v = ttk.Label(c, text="—", style="CardBig.TLabel")
            v.pack(anchor="w")
            sub = ttk.Label(c, text="", style="CardMuted.TLabel")
            sub.pack(anchor="w")
            self.card_vals.append((v, sub))

        chart = ttk.Frame(self, style="Card.TFrame", padding=(10, 8))
        chart.pack(fill="both", expand=True, padx=14, pady=6)
        self.lbl_chart = ttk.Label(chart, text="", style="CardTitle.TLabel")
        self.lbl_chart.pack(anchor="w")
        self.canvas = tk.Canvas(chart, height=160, highlightthickness=0, bg=COLORS["card"])
        self.canvas.pack(fill="both", expand=True)
        self.legend = tk.Canvas(chart, height=24, highlightthickness=0, bg=COLORS["card"])
        self.legend.pack(fill="x")
        self.canvas.bind("<Configure>", lambda e: self.draw())
        self.canvas.bind("<Motion>", self.hover)
        self.canvas.bind("<Leave>", lambda e: self.canvas.delete("tip"))
        self.canvas.bind("<Button-1>", self.click)

        rank = ttk.Frame(self, style="Card.TFrame", padding=(10, 8))
        rank.pack(fill="both", expand=True, padx=14, pady=(0, 6))
        head = ttk.Frame(rank, style="CardIn.TFrame")
        head.pack(fill="x")
        self.lbl_rank = ttk.Label(head, text="", style="CardTitle.TLabel")
        self.lbl_rank.pack(side="left")
        self.btn_all = ttk.Button(head, text=t("顯示整段期間"), command=lambda: (setattr(self, "selected", None), self.refresh()))
        self.rank = tk.Canvas(rank, height=120, highlightthickness=0, bg=COLORS["card"])
        self.rank.pack(fill="both", expand=True)
        self.rank.bind("<Configure>", lambda e: self.draw_rank())
        self.lbl_note = ttk.Label(self, text="", style="Muted.TLabel", wraplength=720, justify="left")
        self.lbl_note.pack(side="bottom", anchor="w", padx=14, pady=(0, 8), before=chart)   # 固定在底部
        self._mode_buttons()

    def range_key(self) -> str:
        """目前選的期間（內部 key，中文）。"""
        i = self.cmb_range.current()
        return RANGES[i] if 0 <= i < len(RANGES) else RANGES[0]

    def _mode_buttons(self):
        self.btn_sites.config(style="SegOn.TButton" if self.mode == "sites" else "Seg.TButton")
        self.btn_apps.config(style="SegOn.TButton" if self.mode == "apps" else "Seg.TButton")

    def set_mode(self, m):
        self.mode = m
        self._mode_buttons()
        self.refresh()

    # ------------------------------------------------------------ 資料
    def label(self, key: str) -> str:
        if self.mode == "sites":
            return key
        name = self.names.get(key) or (key[:-4] if key.endswith(".exe") else key)
        if list(self.names.values()).count(name) > 1:      # 兩個程式顯示名稱一樣（例如兩個 Python）
            name = t("{name}（{key}）", name=name, key=key)
        return name

    def refresh(self):
        days = range_days(self.range_key())
        self.days = days
        self.daily = []                          # [(date, {key: sec})]
        self.names: dict[str, str] = {}
        for d in days:
            dd = U.load_day(d.isoformat())
            self.names.update(dd.get("names", {}))
            self.daily.append((d, dict(dd.get(self.mode, {}))))
        totals: dict[str, float] = {}
        for _, m in self.daily:
            for k, v in m.items():
                totals[k] = totals.get(k, 0.0) + v
        n = 10 if self.cmb_top.current() == 1 else 5
        self.top = [k for k, _ in sorted(totals.items(), key=lambda kv: -kv[1])[:n]]
        self.colors = {k: PALETTE[i % len(PALETTE)] for i, k in enumerate(self.top)}
        self.totals = totals

        total = sum(totals.values())
        used_days = [d for d, m in self.daily if sum(m.values()) > 0]
        (v1, s1), (v2, s2), (v3, s3) = self.card_vals
        v1.config(text=fmt_h(total))
        s1.config(text=f"{days[0].month}/{days[0].day} – {days[-1].month}/{days[-1].day}")
        v2.config(text=fmt_h(total / len(used_days)) if used_days else "—")
        s2.config(text=t("有紀錄 {n} 天", n=len(used_days)))
        if self.top:
            v3.config(text=short(self.label(self.top[0]), 16))
            s3.config(text=t("{time}（{pct}%）", time=fmt_h(totals[self.top[0]]),
                              pct=f"{100 * totals[self.top[0]] / total:.0f}"))
        else:
            v3.config(text="—")
            s3.config(text="")
        self.lbl_chart.config(text=t("每天使用的網站") if self.mode == "sites" else t("每天使用的程式"))
        rec = U.recorded_days()
        self.lbl_note.config(text=(t("從 {date} 開始記錄　·　", date=rec[0][5:].replace("-", "/")) if rec
                                   else t("還沒有任何紀錄　·　"))
                             + t("超過 {n} 分鐘沒有操作不計時（全螢幕或播放影片除外）　·　", n=U.IDLE_LIMIT // 60)
                             + t("點柱子可以只看那一天　·　資料只存在這台電腦"))
        self.draw()
        self.draw_rank()
        if self._job:
            self.after_cancel(self._job)
        self._job = self.after(REFRESH_MS, self.refresh)

    # ------------------------------------------------------------ 圖表
    def draw(self):
        c = self.canvas
        c.delete("all")
        if not hasattr(self, "daily"):
            return
        w, h = c.winfo_width(), c.winfo_height()
        left, right, top, bottom = 46, 10, 10, 26
        ph = h - top - bottom
        day_tot = [sum(m.values()) for _, m in self.daily]
        peak = max(day_tot + [1])
        step = 1800 if peak <= 3 * 3600 else 3600 if peak <= 8 * 3600 else 7200
        ymax = max(step, ((int(peak) // step) + 1) * step)
        for yv in range(0, int(ymax) + 1, step):           # 格線與時間刻度
            y = top + ph - ph * yv / ymax
            c.create_line(left, y, w - right, y, fill=COLORS["line"])
            c.create_text(left - 6, y, text=t("{h} 小時", h=f"{yv / 3600:g}") if yv else "0", anchor="e",
                          fill=COLORS["muted"], font=(FONT, 8))
        n = len(self.daily)
        slot = (w - left - right) / n
        bw = max(4, min(42, slot * 0.62))
        self.bars = []
        label_every = 1 if n <= 10 else (2 if n <= 16 else 5)
        for i, (d, m) in enumerate(self.daily):
            x = left + slot * i + slot / 2
            y = top + ph
            sel = self.selected == d
            parts = [(k, m.get(k, 0.0)) for k in self.top] + [("__other", sum(v for k, v in m.items() if k not in self.top))]
            for k, v in parts:
                if v <= 0:
                    continue
                hh = ph * v / ymax
                c.create_rectangle(x - bw / 2, y - hh, x + bw / 2, y,
                                   fill=self.colors.get(k, OTHER), outline=COLORS["card"], width=1)
                y -= hh
            if sel:
                c.create_rectangle(x - bw / 2 - 3, y - 3, x + bw / 2 + 3, top + ph + 1, outline=COLORS["accent"], width=2)
            if i % label_every == 0 or i == n - 1:
                lbl = t("今天") if d == date.today() else (f"{d.month}/{d.day}" if n > 7 else f"{wd(d.weekday())} {d.day}")
                c.create_text(x, top + ph + 13, text=lbl, fill=COLORS["text"] if sel else COLORS["muted"],
                              font=(FONT, 8, "bold" if sel else "normal"))
            self.bars.append((left + slot * i, left + slot * (i + 1), d, m))
        self.draw_legend()

    def draw_legend(self):
        g = self.legend
        g.delete("all")
        x = 4
        items = [(self.label(k), self.colors[k]) for k in self.top] + ([(t("其他"), OTHER)] if self.totals else [])
        for name, col in items:
            g.create_rectangle(x, 7, x + 11, 18, fill=col, outline="")
            tid = g.create_text(x + 16, 12, text=short(name, 18), anchor="w", fill=COLORS["text"], font=(FONT, 9))
            x = g.bbox(tid)[2] + 14

    def _bar_at(self, x):
        return next((b for b in getattr(self, "bars", []) if b[0] <= x < b[1]), None)

    def hover(self, e):
        c = self.canvas
        c.delete("tip")
        b = self._bar_at(e.x)
        if not b:
            return
        _, _, d, m = b
        lines = [t("{date}（{wd}）　共 {total}", date=f"{d.month}/{d.day}", wd=wd(d.weekday()),
                   total=fmt_h(sum(m.values())))]
        for k in self.top:
            if m.get(k):
                lines.append(f"■ {short(self.label(k), 20)}　{fmt_h(m[k])}")
        other = sum(v for k, v in m.items() if k not in self.top)
        if other:
            lines.append(t("■ 其他　{time}", time=fmt_h(other)))
        text = "\n".join(lines)
        x = min(e.x + 14, c.winfo_width() - 210)
        tid = c.create_text(x + 10, e.y + 10, text=text, anchor="nw", font=(FONT, 9), fill="#ffffff", tags="tip")
        x0, y0, x1, y1 = c.bbox(tid)
        if y1 > c.winfo_height() - 2:            # 太靠下就往上放
            c.move(tid, 0, c.winfo_height() - 2 - y1)
            x0, y0, x1, y1 = c.bbox(tid)
        r = c.create_rectangle(x0 - 8, y0 - 6, x1 + 8, y1 + 6, fill="#1f2a3a", outline="", tags="tip")
        c.tag_lower(r, tid)

    def click(self, e):
        b = self._bar_at(e.x)
        if b:
            self.selected = None if self.selected == b[2] else b[2]
            self.draw()
            self.draw_rank()

    # ------------------------------------------------------------ 排行
    def _icon(self, key):
        if key == "其他" or key.startswith("其他"):
            return None
        from focuslock.icons import shared
        icons = shared(self, 18)
        if not getattr(self, "_icons_sub", False):
            self._icons_sub = True
            icons.subscribe(self.draw_rank)
        return icons.get("site" if self.mode == "sites" else "app", key)

    def draw_rank(self):
        c = self.rank
        c.delete("all")
        if not hasattr(self, "totals"):
            return
        if self.selected:
            m = next((mm for d, mm in self.daily if d == self.selected), {})
            d = self.selected
            self.lbl_rank.config(text=t("{date}（{wd}）排行", date=f"{d.month}/{d.day}", wd=wd(d.weekday())))
            self.btn_all.pack(side="right")
        else:
            m = self.totals
            self.lbl_rank.config(text=t("{range}排行", range=t(self.range_key())))
            self.btn_all.pack_forget()
        rows = sorted(m.items(), key=lambda kv: -kv[1])[:10]
        total = sum(m.values()) or 1
        w = c.winfo_width()
        if not rows:
            c.create_text(4, 14, text=t("這段期間沒有紀錄"), anchor="w", fill=COLORS["muted"], font=(FONT, 9))
            return
        cols = 2 if len(rows) > 5 else 1
        colw = (w - 16) / cols
        for i, (k, v) in enumerate(rows):
            col, row = divmod(i, (len(rows) + cols - 1) // cols)
            x = col * (colw + 16)
            y = row * 26 + 10
            color = self.colors.get(k, OTHER)
            c.create_oval(x, y - 4, x + 8, y + 4, fill=color, outline="")
            img = self._icon(k)
            if img:
                c.create_image(x + 14, y, image=img, anchor="w")
            c.create_text(x + 36, y, text=short(self.label(k), 24), anchor="w", fill=COLORS["text"], font=(FONT, 10))
            c.create_text(x + colw, y, text=f"{fmt_h(v)}　{100 * v / total:.0f}%", anchor="e",
                          fill=COLORS["muted"], font=(FONT, 9))
            c.create_rectangle(x + 36, y + 11, x + colw, y + 13, fill=COLORS["track"], outline="")
            c.create_rectangle(x + 36, y + 11, x + 36 + max(3, (colw - 36) * v / rows[0][1]), y + 13,
                               fill=color, outline="")

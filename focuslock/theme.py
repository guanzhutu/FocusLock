"""FocusLock 介面的外觀：配色、字型、ttk 樣式（以 clam 為基礎的扁平風格）。"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

FONT = "Microsoft JhengHei UI"
COLORS = {
    "bg": "#f4f5f7", "card": "#ffffff", "line": "#e1e4ea", "text": "#1f2328", "muted": "#6a6f76",
    "accent": "#3d6fb6", "accent_hover": "#335f9d", "accent_soft": "#e7eefa",
    "ok": "#2a7a2a", "warn": "#b03000", "track": "#e8ecf2", "header": "#1f2a3a", "header_text": "#ffffff",
}

# 圖表用的分類色（同一個網站 / 程式永遠同一個顏色）；「其他」用灰色
PALETTE = ["#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2", "#edc948",
           "#b07aa1", "#ff9da7", "#9c755f", "#5b8ff9"]
OTHER = "#c9ced6"


def apply_theme(root: tk.Tk) -> ttk.Style:
    c = COLORS
    s = ttk.Style(root)
    s.theme_use("clam")
    root.configure(bg=c["bg"])
    # 注意：不要用 "*Font"，它會蓋掉 ttk 樣式裡設定的字型（大標題、卡片數字會變回一般大小）
    for w in ("Text", "Listbox", "Entry", "Spinbox", "Label", "Button", "Checkbutton", "Radiobutton", "Message"):
        root.option_add(f"*{w}.font", (FONT, 10))
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))
    root.option_add("*Text.background", c["card"])
    root.option_add("*Text.relief", "flat")
    root.option_add("*Text.highlightThickness", 1)
    root.option_add("*Text.highlightBackground", c["line"])
    root.option_add("*Text.highlightColor", c["accent"])

    base = dict(background=c["bg"], foreground=c["text"], font=(FONT, 10))
    s.configure(".", **base, bordercolor=c["line"], lightcolor=c["bg"], darkcolor=c["bg"],
                troughcolor=c["track"], focuscolor=c["accent"], selectbackground=c["accent"],
                selectforeground="#ffffff", fieldbackground=c["card"])
    s.configure("TFrame", background=c["bg"])
    s.configure("TLabel", background=c["bg"], foreground=c["text"])
    s.configure("Title.TLabel", font=(FONT, 15, "bold"))
    s.configure("Big.TLabel", font=(FONT, 16, "bold"))
    s.configure("Muted.TLabel", foreground=c["muted"])
    s.configure("Hint.TLabel", foreground=c["muted"])

    # 卡片
    s.configure("Card.TFrame", background=c["card"], relief="solid", borderwidth=1, bordercolor=c["line"])
    s.configure("CardIn.TFrame", background=c["card"], relief="flat", borderwidth=0)   # 卡片裡面的排版框（沒有框線）
    for name, extra in (("CardTitle.TLabel", {"font": (FONT, 11, "bold")}),
                        ("CardMuted.TLabel", {"foreground": c["muted"]}),
                        ("Card.TLabel", {}),
                        ("CardBig.TLabel", {"font": (FONT, 18, "bold")})):
        s.configure(name, background=c["card"], **extra)
    s.configure("Card.TRadiobutton", background=c["card"], padding=(2, 3))
    s.configure("Card.TCheckbutton", background=c["card"])
    # 選中的圓點 / 勾勾用強調色，比較看得出選了哪個
    for w in ("TRadiobutton", "Card.TRadiobutton", "TCheckbutton", "Card.TCheckbutton"):
        s.map(w, indicatorbackground=[("selected", c["accent"]), ("!selected", c["card"])],
              indicatorforeground=[("selected", "#ffffff")])
    s.map("Card.TRadiobutton", background=[("active", c["accent_soft"])])
    s.map("Card.TCheckbutton", background=[("active", c["accent_soft"])])

    # 按鈕
    s.configure("TButton", background=c["card"], foreground=c["text"], padding=(10, 4),
                bordercolor=c["line"], lightcolor=c["card"], darkcolor=c["card"], relief="flat")
    s.map("TButton", background=[("disabled", c["bg"]), ("pressed", c["track"]), ("active", c["accent_soft"])],
          foreground=[("disabled", "#a4a9b0")], bordercolor=[("active", c["accent"])])
    s.configure("Accent.TButton", background=c["accent"], foreground="#ffffff", bordercolor=c["accent"],
                lightcolor=c["accent"], darkcolor=c["accent"], font=(FONT, 10, "bold"))
    s.map("Accent.TButton", background=[("disabled", "#aeb9c9"), ("pressed", c["accent_hover"]),
                                        ("active", c["accent_hover"])],
          foreground=[("disabled", "#eef1f5")], bordercolor=[("active", c["accent_hover"])])
    s.configure("Seg.TButton", padding=(14, 4))
    s.configure("SegOn.TButton", padding=(14, 4), background=c["accent"], foreground="#ffffff",
                bordercolor=c["accent"], lightcolor=c["accent"], darkcolor=c["accent"])
    s.map("SegOn.TButton", background=[("active", c["accent_hover"])])

    # 分頁
    s.configure("TNotebook", background=c["bg"], borderwidth=0, tabmargins=(12, 8, 12, 0))
    s.configure("TNotebook.Tab", background=c["bg"], foreground=c["muted"], padding=(16, 7),
                font=(FONT, 10, "bold"), borderwidth=0)
    # 選中的分頁不要改變大小（clam 預設會讓選中的分頁「塌陷」），也拿掉虛線焦點框，只用顏色區分
    s.map("TNotebook.Tab", background=[("selected", c["card"]), ("active", c["accent_soft"])],
          foreground=[("selected", c["accent"])], expand=[("selected", (0, 0, 0, 0))],
          padding=[("selected", (16, 7))])
    s.layout("TNotebook.Tab", [("Notebook.tab", {"sticky": "nswe", "children": [
        ("Notebook.padding", {"side": "top", "sticky": "nswe", "children": [
            ("Notebook.label", {"side": "top", "sticky": ""})]})]})])

    # 表格
    s.configure("Treeview", background=c["card"], fieldbackground=c["card"], rowheight=28,
                bordercolor=c["line"], lightcolor=c["card"], darkcolor=c["card"])
    s.configure("Treeview.Heading", background="#eef1f5", foreground=c["muted"], font=(FONT, 9, "bold"),
                relief="flat", padding=(6, 5))
    s.map("Treeview.Heading", background=[("active", c["accent_soft"])])
    s.map("Treeview", background=[("selected", c["accent_soft"])], foreground=[("selected", c["text"])])

    # 其他元件
    s.configure("TLabelframe", background=c["bg"], bordercolor=c["line"], relief="solid", borderwidth=1)
    s.configure("TLabelframe.Label", background=c["bg"], foreground=c["muted"], font=(FONT, 9, "bold"))
    for w in ("TEntry", "TSpinbox", "TCombobox"):
        s.configure(w, fieldbackground=c["card"], bordercolor=c["line"], lightcolor=c["card"],
                    darkcolor=c["card"], padding=(6, 3), arrowsize=13)
        s.map(w, bordercolor=[("focus", c["accent"])], fieldbackground=[("disabled", c["bg"])])
    s.configure("TCheckbutton", background=c["bg"])
    s.configure("TRadiobutton", background=c["bg"])
    s.map("TCheckbutton", background=[("active", c["bg"])])
    s.map("TRadiobutton", background=[("active", c["bg"])])
    s.configure("Accent.Horizontal.TProgressbar", background=c["accent"], troughcolor=c["track"],
                bordercolor=c["track"], lightcolor=c["accent"], darkcolor=c["accent"], thickness=8)
    s.configure("Vertical.TScrollbar", background=c["bg"], troughcolor=c["bg"], bordercolor=c["bg"],
                arrowcolor=c["muted"], lightcolor=c["bg"], darkcolor=c["bg"])
    return s

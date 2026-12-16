"""FocusLock 操作介面。以一般使用者身分執行，透過本機連線指揮背景引擎。"""
from __future__ import annotations

import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from focuslock import i18n                         # noqa: E402
from focuslock.i18n import t                       # noqa: E402
from focuslock.core import display_name            # noqa: E402

i18n.load_user_lang()                              # 介面語言（預設中文）；要在其他 gui_* 模組之前

from focuslock.blockers import list_processes   # noqa: E402
from focuslock.common import send_request        # noqa: E402
from focuslock.gui_allowance import AllowanceTab  # noqa: E402
from focuslock.gui_picker import Picker           # noqa: E402
from focuslock.gui_schedule import ScheduleTab    # noqa: E402
from focuslock.gui_usage import UsageTab          # noqa: E402
from focuslock.theme import COLORS, apply_theme   # noqa: E402

CONFIRM_PHRASE = "我確定要放棄這次專注"
FONT = "Microsoft JhengHei UI"
ALL_LISTS = "（全部清單）"


def fmt_duration(sec: float) -> str:
    sec = int(sec)
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    return (t("{d} 天 ", d=d) if d else "") + f"{h:02d}:{m:02d}:{s:02d}"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(t("FocusLock 專注鎖"))
        # 高度別超過約 720：螢幕有 125～150% 縮放時，太高的視窗底部會跑出螢幕
        self.geometry("780x720" + self._centered(780, 720))
        self.minsize(680, 620)
        apply_theme(self)
        self.status: dict | None = None
        self.cur_list = "default"          # 目前在編輯的清單 id
        self.loaded_list = None            # 文字框目前顯示的是哪份清單（None = 還沒載入）
        self.loaded_text = None            # 載入時的文字內容（判斷有沒有改過）
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self.poll)
        # 系統匣選單：啟動參數 --do <動作>，或已經開著時讀 gui_request.json
        self._req_seen = time.time()
        if "--do" in sys.argv[1:-1]:
            act = sys.argv[sys.argv.index("--do") + 1]
            self.after(800, lambda: self.do(act))

    def do(self, action: str):
        """系統匣選單要求的動作。"""
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
        except tk.TclError:
            pass
        if action in ("earn", "atoken", "allowance"):
            self.nb.select(self.allowance_tab)
        elif action == "usage":
            self.nb.select(self.usage_tab)
            self.usage_tab.refresh()
        if action == "earn":
            self.allowance_tab.earn()
        elif action == "atoken" and self.status:
            self.allowance_tab.use_allowance_token()

    def _check_request(self):
        from focuslock.tray import request_path
        try:
            import json
            r = json.loads(request_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if r.get("ts", 0) > self._req_seen:
            self._req_seen = r["ts"]
            self.do(r.get("action", "open"))

    def _centered(self, w: int, h: int) -> str:
        """開啟時置中：放在滑鼠所在那個螢幕的工作區（不含工作列）正中間。回傳 "+x+y"。"""
        title = 32                                   # 標題列大約高度（Tk 的 h 不含標題列）
        try:
            import ctypes
            from ctypes import wintypes

            class MONITORINFO(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
            u32 = ctypes.WinDLL("user32")         # 自己的一份，不影響其他地方的 argtypes 設定
            u32.MonitorFromPoint.restype = wintypes.HMONITOR
            u32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            u32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
            pt = wintypes.POINT()
            u32.GetCursorPos(ctypes.byref(pt))
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            u32.GetMonitorInfoW(u32.MonitorFromPoint(pt, 2), ctypes.byref(mi))   # 2 = 最近的螢幕
            left, top, right, bottom = mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom
        except Exception:
            left, top, right, bottom = 0, 0, self.winfo_screenwidth(), self.winfo_screenheight() - 48
        x = left + max(0, (right - left - w) // 2)
        y = top + max(0, (bottom - top - h - title) // 2)
        return f"+{x}+{y}"

    def toggle_lang(self):
        import subprocess
        from focuslock import i18n
        new = "en" if i18n.LANG == "zh" else "zh"
        if not self._confirm_close():
            return
        i18n.save_user_lang(new)
        self.call({"cmd": "set_lang", "lang": new}, quiet=True)     # 舊版引擎不認得也沒關係
        gui = str(Path(__file__).resolve())
        subprocess.Popen([sys.executable, gui], close_fds=True)
        self.destroy()

    def _confirm_close(self) -> bool:
        """關閉前檢查有沒有沒儲存的變更（關閉視窗、切換語言共用）。"""
        if self.lists_dirty() and not messagebox.askyesno("FocusLock", t("清單有還沒儲存的變更，確定要關閉嗎？")):
            return False
        if self.schedule_tab.dirty:
            ans = messagebox.askyesnocancel("FocusLock", t("定時封鎖有還沒儲存的變更。\n\n要先儲存嗎？\n"
                                                         "（是 = 儲存、否 = 不儲存直接關閉、取消 = 回去）"))
            if ans is None:
                return False
            if ans and not self.schedule_tab.save():
                return False
        return True

    def on_close(self):
        """有還沒儲存的變更時先問。"""
        if not self._confirm_close():
            return
        self.destroy()

    # ------------------------------------------------------------ 介面
    def _build(self):
        # 頂端深色標題列：不論在哪個分頁都看得到目前狀態
        head = tk.Frame(self, bg=COLORS["header"], height=52)
        head.pack(fill="x")
        head.pack_propagate(False)
        tk.Label(head, text="🔒  FocusLock", bg=COLORS["header"], fg=COLORS["header_text"],
                 font=(FONT, 14, "bold")).pack(side="left", padx=16)
        self.head_status = tk.Label(head, text="", bg=COLORS["header"], fg="#c9d3e3", font=(FONT, 10))
        self.head_status.pack(side="right", padx=16)
        self.head_chip = tk.Label(head, text="", bg="#2f7d4f", fg="#ffffff", font=(FONT, 9, "bold"), padx=10, pady=3)
        self.head_chip.pack(side="right")
        # 語言切換（中文 / EN）：按了之後存設定、告訴引擎，然後用新語言重新開啟視窗
        from focuslock import i18n
        tk.Button(head, text="EN" if i18n.LANG == "zh" else "中文", command=self.toggle_lang,
                  bg=COLORS["header"], fg=COLORS["header_text"], activebackground="#2b3a4f",
                  activeforeground="#ffffff", relief="flat", bd=0, padx=10, cursor="hand2",
                  font=(FONT, 9, "bold")).pack(side="right", padx=(0, 8), before=self.head_chip)

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True)
        self.nb = nb
        # 分頁順序：每日額度（最常用，放第一個）→ 封鎖 → 定時封鎖 → 使用時間
        self.allowance_tab = AllowanceTab(nb, self)
        nb.add(self.allowance_tab, text=t("  每日額度  "))
        root = ttk.Frame(nb)
        nb.add(root, text=t("  封鎖  "))
        self.schedule_tab = ScheduleTab(nb, self)
        nb.add(self.schedule_tab, text=t("  定時封鎖  "))
        self.usage_tab = UsageTab(nb)
        nb.add(self.usage_tab, text=t("  使用時間  "))
        nb.bind("<<NotebookTabChanged>>",
                lambda e: self.usage_tab.refresh() if nb.select() == str(self.usage_tab) else None)

        pad = {"padx": 12, "pady": 5}
        top = ttk.Frame(root)
        top.pack(fill="x", **pad)
        self.lbl_status = ttk.Label(top, text=t("連線中…"), style="Big.TLabel")
        self.lbl_status.pack(anchor="w")
        self.lbl_sub = ttk.Label(top, text="", style="Hint.TLabel", wraplength=680, justify="left")
        self.lbl_sub.pack(anchor="w")

        # ---- 清單選擇 ----
        sel = ttk.Frame(root)
        sel.pack(fill="x", **pad)
        ttk.Label(sel, text=t("清單：")).pack(side="left")
        self.cmb_list = ttk.Combobox(sel, state="readonly", width=18)
        self.cmb_list.pack(side="left")
        self.cmb_list.bind("<<ComboboxSelected>>", lambda e: self.switch_list())
        ttk.Button(sel, text=t("新增清單"), command=self.new_list).pack(side="left", padx=(8, 0))
        ttk.Button(sel, text=t("重新命名"), command=self.rename_list).pack(side="left", padx=(4, 0))
        ttk.Button(sel, text=t("刪除清單"), command=self.delete_list).pack(side="left", padx=(4, 0))
        self.lbl_list_state = ttk.Label(sel, text="", foreground="#b03000")
        self.lbl_list_state.pack(side="left", padx=(10, 0))

        lists = ttk.Frame(root)
        lists.pack(fill="both", expand=True, **pad)
        lists.columnconfigure((0, 1, 2), weight=1, uniform="cols")
        lists.rowconfigure(1, weight=1)
        heads = (t("網站（例如 youtube.com）"), t("程式（例如 discord.exe）"), t("網址關鍵字（例如 youtube.com/shorts）"))
        self.txts = []
        for i, h in enumerate(heads):
            ttk.Label(lists, text=h, wraplength=210).grid(row=0, column=i, sticky="w", padx=(0 if i == 0 else 8, 0))
            box = tk.Text(lists, height=5, width=20, undo=True)
            box.grid(row=1, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            self.txts.append(box)
        self.txt_sites, self.txt_apps, self.txt_kws = self.txts
        btns = ttk.Frame(lists)
        btns.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        ttk.Button(btns, text=t("儲存清單"), style="Accent.TButton", command=self.save_lists).pack(side="left")
        ttk.Button(btns, text=t("還原"), command=lambda: self.reload_lists(force=True)).pack(side="left", padx=6)
        ttk.Button(btns, text=t("✓ 常用網站…"), command=lambda: Picker(self, 0)).pack(side="left", padx=(10, 0))
        self.btn_exc = ttk.Button(btns, text=t("例外…"), command=lambda: Picker(self, 1))
        self.btn_exc.pack(side="left", padx=4)
        ttk.Button(btns, text=t("★ 推薦"), command=self.recommend).pack(side="left")
        ttk.Button(btns, text=t("＋ 執行中的程式…"), command=self.pick_process).pack(side="right")
        self.lbl_lock_hint = ttk.Label(lists, text="", style="Hint.TLabel")
        self.lbl_lock_hint.grid(row=3, column=0, columnspan=3, sticky="w")

        # ---- 開始封鎖 ----
        start = ttk.LabelFrame(root, text=t("開始封鎖"))
        start.pack(fill="x", **pad)
        start.columnconfigure(1, weight=1)
        self.var_mode = tk.StringVar(value="for")
        self._mode_widgets = {"for": [], "until": [], "pomo": []}

        def radio(row, text, value):
            ttk.Radiobutton(start, text=t(text), value=value, variable=self.var_mode,
                            command=self._mode_changed).grid(row=row, column=0, sticky="w", padx=(10, 4), pady=2)

        # 倒數
        radio(0, "倒數", "for")
        r1 = ttk.Frame(start)
        r1.grid(row=0, column=1, sticky="w", pady=(6, 2))
        self.var_h, self.var_m, self.var_s = tk.StringVar(value="1"), tk.StringVar(value="0"), tk.StringVar(value="0")
        for var, top_, w, unit in ((self.var_h, 720, 5, t("小時")), (self.var_m, 59, 4, t("分")), (self.var_s, 59, 4, t("秒"))):
            sp = ttk.Spinbox(r1, from_=0, to=top_, width=w, textvariable=var)
            sp.pack(side="left", padx=(0, 2))
            ttk.Label(r1, text=unit).pack(side="left", padx=(0, 8))
            self._mode_widgets["for"].append(sp)
        for label, secs in ((t("10 秒測試"), 10), (t("25 分"), 25 * 60), (t("1 小時"), 3600)):
            ttk.Button(r1, text=label, width=8, command=lambda s=secs: self._set_preset(s)).pack(side="left", padx=(0, 4))

        # 封鎖到
        radio(1, "封鎖到", "until")
        r2 = ttk.Frame(start)
        r2.grid(row=1, column=1, sticky="w", pady=2)
        lt = time.localtime(time.time() + 3600)
        self.var_uh = tk.StringVar(value=f"{lt.tm_hour:02d}")
        self.var_um = tk.StringVar(value="00" if lt.tm_min < 30 else "30")
        for var, top_ in ((self.var_uh, 23), (self.var_um, 59)):
            sp = ttk.Spinbox(r2, from_=0, to=top_, width=3, textvariable=var, format="%02.0f", wrap=True,
                             command=self._update_until_preview)
            sp.pack(side="left")
            if var is self.var_uh:
                ttk.Label(r2, text=":").pack(side="left")
            self._mode_widgets["until"].append(sp)
            var.trace_add("write", lambda *a: self._update_until_preview())
        self.lbl_until = ttk.Label(r2, text="", style="Hint.TLabel")
        self.lbl_until.pack(side="left", padx=(10, 0))

        # 番茄鐘
        radio(2, "番茄鐘", "pomo")
        r3 = ttk.Frame(start)
        r3.grid(row=2, column=1, sticky="w", pady=2)
        self.var_pw, self.var_pb, self.var_pr = tk.StringVar(value="25"), tk.StringVar(value="5"), tk.StringVar(value="4")
        for label, var, top_, unit in ((t("專注"), self.var_pw, 240, t("分")), (t("休息"), self.var_pb, 120, t("分")),
                                       (t("共"), self.var_pr, 12, t("輪"))):
            ttk.Label(r3, text=label).pack(side="left", padx=(0, 2))
            sp = ttk.Spinbox(r3, from_=1, to=top_, width=4, textvariable=var)
            sp.pack(side="left", padx=(0, 2))
            ttk.Label(r3, text=unit).pack(side="left", padx=(0, 10))
            self._mode_widgets["pomo"].append(sp)

        # 套用到哪份清單
        r4 = ttk.Frame(start)
        r4.grid(row=3, column=0, columnspan=2, sticky="w", padx=10, pady=(4, 8))
        ttk.Label(r4, text=t("套用到：")).pack(side="left")
        self.cmb_target = ttk.Combobox(r4, state="readonly", width=20)
        self.cmb_target.pack(side="left")

        self.btn_start = ttk.Button(start, text=t("開始封鎖"), style="Accent.TButton", command=self.start_block)
        self.btn_start.grid(row=0, column=2, rowspan=4, padx=10)
        self._mode_changed()

        # ---- 重置券 ----
        tok = ttk.LabelFrame(root, text=t("重置券（立即結束倒數、番茄鐘、定時封鎖）"))
        tok.pack(fill="x", **pad)
        self.lbl_tokens = ttk.Label(tok, text="")
        self.lbl_tokens.pack(side="left", padx=10, pady=8)
        self.btn_token = ttk.Button(tok, text=t("使用重置券"), command=self.use_token)
        self.btn_token.pack(side="right", padx=10)
        # 「開始封鎖」和「重置券」固定在底部，視窗矮的時候被壓縮的是清單文字框
        for w in (start, tok):
            w.pack_forget()
        tok.pack(side="bottom", fill="x", padx=12, pady=(5, 10), before=lists)
        start.pack(side="bottom", fill="x", padx=12, pady=5, before=lists)

    def _set_preset(self, secs: int):
        self.var_mode.set("for")
        self._mode_changed()
        self.var_h.set(str(secs // 3600))
        self.var_m.set(str(secs % 3600 // 60))
        self.var_s.set(str(secs % 60))

    def _mode_changed(self):
        mode = self.var_mode.get()
        for m, ws in self._mode_widgets.items():
            for w in ws:
                w.state(["!disabled"] if m == mode else ["disabled"])
        self._update_until_preview()
        if hasattr(self, "btn_start"):
            self._start_label()

    def _start_label(self):
        st = self.status or {}
        if st.get("timer_lists") and self.var_mode.get() != "pomo":
            text = "延長封鎖"
        else:
            text = "開始封鎖"
        self.btn_start.config(text=t(text))

    def until_seconds(self) -> tuple[int, float] | None:
        """「封鎖到 HH:MM」距離現在幾秒（已經過了就是明天），以及目標的時間戳。"""
        try:
            h, m = int(self.var_uh.get()), int(self.var_um.get())
        except ValueError:
            return None
        if not (0 <= h <= 23 and 0 <= m <= 59):
            return None
        now = time.time()
        lt = time.localtime(now)
        target = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 0, 0, 0, -1))
        if target <= now:
            target += 86400
        return int(target - now), target

    def _update_until_preview(self):
        if not hasattr(self, "lbl_until"):
            return
        u = self.until_seconds()
        if u is None:
            self.lbl_until.config(text=t("請輸入 00:00～23:59"))
            return
        secs, target = u
        day = t("明天 ") if time.localtime(target).tm_mday != time.localtime().tm_mday else ""
        h, m = divmod((secs + 59) // 60, 60)
        hm = t("{h} 小時 {m} 分", h=h, m=m) if h else t("{m} 分", m=m)
        self.lbl_until.config(text=t("→ {day}{time}，還有 {hm}", day=day,
                                     time=time.strftime('%H:%M', time.localtime(target)), hm=hm))

    # ------------------------------------------------------------ 通訊
    def call(self, msg: dict, quiet: bool = False) -> dict | None:
        try:
            r = send_request(msg)
        except OSError:
            if not quiet:
                messagebox.showerror("FocusLock", t("連不上背景引擎。\n請確認已執行 install.ps1 完成安裝。"))
            return None
        if not r.get("ok") and not quiet:
            messagebox.showwarning("FocusLock", r.get("error", t("未知錯誤")))
        if "locked" in r:
            self.status = r
        return r

    def poll(self):
        r = self.call({"cmd": "status"}, quiet=True)
        if r is None:
            self.status = None
            self.lbl_status.config(text=t("⚠ 背景引擎沒有在執行"), foreground="#b00")
            self.lbl_sub.config(text=t("請以系統管理員身分執行 install.ps1；安裝後引擎最多 1 分鐘內會自動啟動。"))
        else:
            self.render()
        self._check_request()            # 系統匣選單的要求（介面已經開著時）
        self.after(1000, self.poll)

    # ------------------------------------------------------------ 清單
    def lists(self) -> list[dict]:
        return (self.status or {}).get("lists", [])

    def list_by_id(self, lid):
        return next((x for x in self.lists() if x["id"] == lid), None)

    def render(self):
        st = self.status
        # 清單下拉選單
        names = [display_name(x["name"]) for x in self.lists()]        # 預設清單 → Default list（只是顯示）
        if list(self.cmb_list["values"]) != names:
            self.cmb_list["values"] = names
            self.cmb_target["values"] = names + [t(ALL_LISTS)]
        if not self.list_by_id(self.cur_list) and self.lists():
            self.cur_list = self.lists()[0]["id"]
            self.loaded_list = None
        cur = self.list_by_id(self.cur_list)
        if cur:
            if self.cmb_list.get() != display_name(cur["name"]):
                self.cmb_list.set(display_name(cur["name"]))
            if self.cmb_target.get() not in names + [t(ALL_LISTS)]:
                self.cmb_target.set(display_name(cur["name"]))
            if self.loaded_list != self.cur_list:
                self.reload_lists(force=True)
            end = cur.get("lock_end_wall")
            self.lbl_list_state.config(text=t("🔒 鎖定中，到 {time}", time=time.strftime('%m/%d %H:%M', time.localtime(end)))
                                       if cur.get("locked") and end else "")
            self.lbl_lock_hint.config(text=t("這份清單鎖定中：只能新增項目，不能刪除。") if cur.get("locked") else
                                      t("關鍵字：含「/」代表網站＋路徑（例如 youtube.com/shorts 只擋 Shorts）；"
                                        "不含「/」則網址裡有這個字就擋。"))

        # 狀態列
        reasons = st.get("reasons", [])
        if st.get("enforcing", st["locked"]):
            end = time.strftime("%m/%d %H:%M", time.localtime(st["end_time_wall"])) if st["end_time_wall"] else ""
            self.lbl_status.config(text=t("🔒 封鎖中　剩餘 {left}", left=fmt_duration(st['remaining'])), foreground="#b03000")
            how = (t("時間到之前無法關閉，只能使用重置券（每日額度用完的部分要到「每日額度」用額度券或換時間）。")
                   if st["locked"] else t("每日額度用完了：到「每日額度」分頁用額度券，或用「換時間」學習加時。"))
            self.lbl_sub.config(text=t("；").join(reasons)
                                + (t("。預計 {end} 全部結束。", end=end) if end else t("。")) + how)
        else:
            pomo = st.get("pomodoro")
            if pomo:   # 番茄鐘休息中
                left = max(0, pomo["phase_end_wall"] - time.time())
                self.lbl_status.config(text=t("☕ 番茄鐘休息中　{left} 後繼續專注", left=fmt_duration(left)), foreground="#2a7a2a")
                self.lbl_sub.config(text=t("第 {round}/{rounds} 輪", round=pomo['round'], rounds=pomo['rounds']))
            else:
                self.lbl_status.config(text=t("🔓 目前沒有封鎖"), foreground="#2a7a2a")
                nxt = st.get("next_schedule_wall", 0)
                self.lbl_sub.config(text=(t("下一次定時封鎖：") + time.strftime("%m/%d %H:%M", time.localtime(nxt)))
                                    if nxt else "")
        self._start_label()
        # 標題列狀態
        if st.get("enforcing", st["locked"]):
            self.head_chip.config(text=t("封鎖中"), bg="#b5472a")
            self.head_status.config(text=t("剩餘 {left}　·　重置券 {tl}/{tw}　·　額度券 {al}/{aw}",
                                           left=fmt_duration(st['remaining']), tl=st['tokens_left'],
                                           tw=st['tokens_per_week'], al=st.get('allowance_tokens_left', 0),
                                           aw=st.get('allowance_tokens_per_week', 3)))
        else:
            self.head_chip.config(text=t("自由時間"), bg="#2f7d4f")
            act = next((p["name"] for p in st.get("allowance_profiles", []) if p["id"] == st.get("active_profile")), "")
            self.head_status.config(text=(t("今天額度方案：{act}　·　", act=act) if act else "")
                                    + t("重置券 {tl}/{tw}　·　額度券 {al}/{aw}", tl=st['tokens_left'],
                                        tw=st['tokens_per_week'], al=st.get('allowance_tokens_left', 0),
                                        aw=st.get('allowance_tokens_per_week', 3)))
        n_exc = len(st.get("exceptions", []))
        self.btn_exc.config(text=t("例外（{n}）…", n=n_exc) if n_exc else t("例外…"))
        self.schedule_tab.update_status(st)
        self.allowance_tab.update_status(st)
        self._update_until_preview()
        self.lbl_tokens.config(text=t("本週剩餘：{left} / {per} 張（每週一補充）", left=st['tokens_left'], per=st['tokens_per_week']))
        self.btn_token.state(["!disabled"] if st["locked"] and st["tokens_left"] > 0
                             else ["disabled"])

    @staticmethod
    def _lines(txt: tk.Text) -> list[str]:
        return [ln.strip() for ln in txt.get("1.0", "end").splitlines() if ln.strip()]

    def _text_now(self):
        return tuple(tuple(self._lines(box)) for box in self.txts)

    def lists_dirty(self) -> bool:
        return self.loaded_text is not None and self._text_now() != self.loaded_text

    def reload_lists(self, force: bool = False):
        cur = self.list_by_id(self.cur_list)
        if not cur:
            return
        for txt, key in ((self.txt_sites, "sites"), (self.txt_apps, "apps"), (self.txt_kws, "keywords")):
            txt.delete("1.0", "end")
            txt.insert("1.0", "\n".join(cur.get(key, [])))
        self.loaded_list = self.cur_list
        self.loaded_text = self._text_now()

    def switch_list(self):
        name = self.cmb_list.get()
        target = next((x for x in self.lists() if display_name(x["name"]) == name), None)
        if not target or target["id"] == self.cur_list:
            return
        if self.lists_dirty():
            ans = messagebox.askyesnocancel("FocusLock", t("這份清單有還沒儲存的變更，要先儲存嗎？"))
            if ans is None:
                self.cmb_list.set(display_name(self.list_by_id(self.cur_list)["name"]))
                return
            if ans and not self.save_lists(quiet=True):
                return
        self.cur_list = target["id"]
        self.cmb_target.set(display_name(target["name"]))
        self.reload_lists(force=True)
        self.render()

    def save_lists(self, quiet: bool = False) -> bool:
        cur = self.list_by_id(self.cur_list)
        if not cur:
            return False
        r = self.call({"cmd": "save_list", "id": self.cur_list, "name": cur["name"],
                       "sites": self._lines(self.txt_sites), "apps": self._lines(self.txt_apps),
                       "keywords": self._lines(self.txt_kws)})
        if r and r.get("ok"):
            self.reload_lists(force=True)   # 顯示正規化後的結果
            if not quiet:
                messagebox.showinfo("FocusLock", t("「{name}」已儲存。", name=cur['name']))
            return True
        return False

    def new_list(self):
        if self.lists_dirty() and not self.save_lists(quiet=True):
            return
        name = simpledialog.askstring(t("新增清單"), t("清單名稱（例如：工作、晚上）："), parent=self)
        if not name or not name.strip():
            return
        r = self.call({"cmd": "save_list", "id": None, "name": name.strip(), "sites": [], "apps": [], "keywords": []})
        if r and r.get("ok"):
            new = next((x for x in reversed(r["lists"]) if x["name"] == name.strip()[:30]), None)
            if new:
                self.cur_list = new["id"]
                self.loaded_list = None
                self.render()

    def rename_list(self):
        cur = self.list_by_id(self.cur_list)
        if not cur:
            return
        name = simpledialog.askstring(t("重新命名"), t("新的清單名稱："), initialvalue=cur["name"], parent=self)
        if not name or not name.strip() or name.strip() == cur["name"]:
            return
        r = self.call({"cmd": "save_list", "id": cur["id"], "name": name.strip(), "sites": cur["sites"],
                       "apps": cur["apps"], "keywords": cur["keywords"]})
        if r and r.get("ok"):
            self.render()

    def delete_list(self):
        cur = self.list_by_id(self.cur_list)
        if not cur:
            return
        if not messagebox.askyesno(t("刪除清單"), t("確定要刪除「{name}」嗎？\n這份清單的定時封鎖也會一起刪除。",
                                                 name=cur['name'])):
            return
        r = self.call({"cmd": "delete_list", "id": cur["id"]})
        if r and r.get("ok"):
            self.loaded_list = None
            self.loaded_text = None
            self.render()

    def recommend(self):
        from focuslock.gui_recommend import RecommendDialog
        if self.lists_dirty() and not self.save_lists(quiet=True):
            return
        RecommendDialog(self)

    def pick_process(self):
        names = sorted({n for _, n in list_processes() if n.lower().endswith(".exe")}, key=str.lower)
        win = tk.Toplevel(self)
        win.title(t("執行中的程式（雙擊加入）"))
        win.geometry("320x420")
        lb = tk.Listbox(win)
        lb.pack(fill="both", expand=True, padx=8, pady=8)
        for n in names:
            lb.insert("end", n)

        def add(_=None):
            sel = lb.curselection()
            if not sel:
                return
            name = lb.get(sel[0]).lower()
            if name not in [x.lower() for x in self._lines(self.txt_apps)]:
                cur = self.txt_apps.get("1.0", "end").rstrip("\n")
                self.txt_apps.delete("1.0", "end")
                self.txt_apps.insert("1.0", (cur + "\n" if cur else "") + name)
        lb.bind("<Double-Button-1>", add)
        ttk.Button(win, text=t("加入選取的程式（記得按儲存清單）"), command=add).pack(pady=(0, 8))

    # ------------------------------------------------------------ 動作
    def target_lists(self) -> tuple[list[str], str]:
        name = self.cmb_target.get()
        if name == t(ALL_LISTS):
            ls = [x for x in self.lists() if x["sites"] or x["apps"] or x["keywords"]]
            return [x["id"] for x in ls], t("全部清單")
        lst = next((x for x in self.lists() if display_name(x["name"]) == name), None)
        return ([lst["id"]], t("「{name}」", name=display_name(lst['name']))) if lst else ([], "")

    def start_block(self):
        if self.lists_dirty() and not self.save_lists(quiet=True):
            return
        ids, label = self.target_lists()
        if not ids:
            messagebox.showwarning("FocusLock", t("請先在清單裡加入要封鎖的網站、程式或關鍵字"))
            return
        mode = self.var_mode.get()
        if mode == "pomo":
            try:
                w, b, n = int(self.var_pw.get()), int(self.var_pb.get()), int(self.var_pr.get())
            except ValueError:
                messagebox.showwarning("FocusLock", t("番茄鐘的時間和輪數請輸入整數"))
                return
            total = n * w + (n - 1) * b
            msg = t("即將開始番茄鐘（{label}）：專注 {w} 分 → 休息 {b} 分，共 {n} 輪，"
                    "約 {h} 小時 {m} 分。\n\n專注時段會封鎖，休息時段自動解除。",
                    label=label, w=w, b=b, n=n, h=total // 60, m=total % 60)
            if not messagebox.askyesno(t("確認"), msg + t("\n開始後無法中途停止，只能使用重置券。確定嗎？")):
                return
            self.call({"cmd": "start_pomodoro", "work": w, "break": b, "rounds": n, "lists": ids})
            return
        until = mode == "until"
        if until:
            u = self.until_seconds()
            if u is None:
                messagebox.showwarning("FocusLock", t("請輸入正確的時間（00:00～23:59）"))
                return
            seconds, target = u
        else:
            try:
                seconds = (int(self.var_h.get() or 0) * 3600 + int(self.var_m.get() or 0) * 60
                           + int(self.var_s.get() or 0))
            except ValueError:
                messagebox.showwarning("FocusLock", t("請輸入整數的小時、分鐘與秒"))
                return
        if seconds < 10:
            messagebox.showwarning("FocusLock", t("封鎖時間至少要 10 秒"))
            return
        extending = any(i in (self.status or {}).get("timer_lists", []) for i in ids)
        if until:
            day = t("明天 ") if time.localtime(target).tm_mday != time.localtime().tm_mday else ""
            msg = t("即將封鎖{label}到 {day}{time}（還有 {left}）。", label=label, day=day,
                    time=time.strftime('%H:%M', time.localtime(target)), left=fmt_duration(seconds))
        elif extending:
            msg = t("即將延長{label} {left}。", label=label, left=fmt_duration(seconds))
        else:
            msg = t("即將封鎖{label} {left}。", label=label, left=fmt_duration(seconds))
        if not messagebox.askyesno(t("確認"), msg + t("\n\n開始後在時間結束前無法取消，只能使用重置券。確定嗎？")):
            return
        self.call({"cmd": "start", "seconds": seconds, "until": until, "lists": ids})

    def use_token(self):
        st = self.status
        if not st:
            return
        win = tk.Toplevel(self)
        win.title(t("使用重置券"))
        win.transient(self)
        win.grab_set()
        ttk.Label(win, text=t("這會立即結束目前所有的封鎖（倒數、番茄鐘、這一段定時；每日額度不包含，請用額度重置券），"
                              "並用掉 1 張重置券（本週剩 {left} 張）。\n\n"
                              "如果確定，請輸入：{phrase}", left=st['tokens_left'], phrase=t(CONFIRM_PHRASE)),
                  justify="left", wraplength=420).pack(padx=16, pady=12)
        var = tk.StringVar()
        ent = ttk.Entry(win, textvariable=var, width=30)
        ent.pack(padx=16)
        ent.focus_set()
        # 擋掉貼上，必須自己打字
        for seq in ("<<Paste>>", "<Control-v>", "<Shift-Insert>"):
            ent.bind(seq, lambda e: "break")

        def go():
            if var.get().strip() != t(CONFIRM_PHRASE):
                messagebox.showwarning("FocusLock", t("輸入的文字不正確"), parent=win)
                return
            r = self.call({"cmd": "use_token"})
            win.destroy()
            if r and r.get("ok"):
                messagebox.showinfo("FocusLock", t("已解除封鎖。本週剩餘 {left} 張重置券。", left=r['tokens_left']))
                self.render()
        ttk.Button(win, text=t("確定使用"), command=go).pack(pady=12)


if __name__ == "__main__":
    App().mainloop()

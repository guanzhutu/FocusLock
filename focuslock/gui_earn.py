"""「換時間」視窗：看完一部隨機教學影片（5～15 分鐘）或通過英文單字測驗，指定的額度今天加時。"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import ttk

from focuslock.i18n import t
from focuslock.theme import COLORS, FONT

MUTED, WARN, OK = COLORS["muted"], COLORS["warn"], COLORS["ok"]


def mmss(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


class EarnDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.nonce = None
        self.started = False             # 影片已開啟 / 測驗已開始（關視窗時不要取消）
        self.q: queue.Queue = queue.Queue()
        self.title(t("換時間"))
        self.geometry("720x700")
        self.configure(bg=COLORS["bg"])
        self.transient(app)
        self.protocol("WM_DELETE_WINDOW", self.close)
        st = app.status or {}
        self.earn = st.get("earn", {})
        # 共用總額度放第一個；共用總額度模式時各項目的分鐘數不算，只能加到共用總額度
        tot = st.get("allowance_total")
        self.items = (([dict(tot, kind="total", target=t("共用總額度"))] if tot else [])
                      + [a for a in st.get("allowances", []) if a.get("enforced", True)])

        ttk.Label(self, text=t("換時間"), style="Title.TLabel").pack(anchor="w", padx=18, pady=(16, 0))
        ttk.Label(self, style="Muted.TLabel", wraplength=600, justify="left",
                  text=t("聽完一課英文、看完一部教學影片，或通過英文單字測驗，選定的額度今天 +{bonus} 分鐘（ELLLO 一課 +15 分）。",
                         bonus=self.earn.get('bonus_minutes', 30))
                       + t("每天最多 {per_day} 次，今天還可以換 {left} 次。",
                           per_day=self.earn.get('per_day', 2), left=self.earn.get('left', 0))).pack(anchor="w", padx=18)

        f = ttk.Frame(self)
        f.pack(fill="x", padx=18, pady=(14, 6))
        ttk.Label(f, text=t("要加時的額度")).pack(side="left")
        labels = []
        for a in self.items:
            left = max(0, int((a.get("limit", a["minutes"] * 60) - a.get("used", 0)) // 60))
            labels.append(t("{target}（已用完）", target=a['target']) if a.get('own_out', a.get('exhausted'))
                          else t("{target}（剩 {left} 分）", target=a['target'], left=left))
        self.cmb = ttk.Combobox(f, state="readonly", values=labels, width=32)
        if labels:
            self.cmb.current(next((i for i, a in enumerate(self.items) if a.get("own_out", a.get("exhausted"))), 0))
        self.cmb.pack(side="left", padx=8)

        cards = ttk.Frame(self)
        cards.pack(fill="x", padx=18, pady=8)
        cards.columnconfigure((0, 1), weight=1, uniform="c")
        self.btn_bbc = self._card(cards, 0, 0, "🎧 BBC 6 Minute English",
                                  t("隨機一集約 6 分鐘的英文節目。\n聽完後做這一集的測驗（單字＋填空），\n答對 80% 通過。"),
                                  t("隨機選一集"), lambda: self.open("bbc"))
        self.btn_elllo = self._card(cards, 0, 1, t("🗣 ELLLO 聽力課（+15 分）"),
                                    t("隨機一課 ELLLO 英文對話，有些附影片，\n附逐字稿。聽完後做這一課的測驗，\n答對 80% 通過。"),
                                    t("隨機選一課"), lambda: self.open("elllo"))
        self.btn_video = self._card(cards, 1, 0, t("🎬 看教學影片"),
                                    t("從 Kurzgesagt、TED-Ed 隨機挑一部\n5～15 分鐘的影片。不能快轉、要保持在\n最前面，看滿 90%。"),
                                    t("隨機選一部影片"), lambda: self.open("video"))
        self.btn_quiz = self._card(cards, 1, 1, t("📝 英文單字測驗"),
                                   t("10 題 TOEFL / GRE 單字選擇題，\n答對 8 題以上通過。"),
                                   t("開始測驗"), lambda: self.open("quiz"))
        self.method_buttons = (self.btn_bbc, self.btn_elllo, self.btn_video, self.btn_quiz)

        self.body = ttk.Frame(self, style="Card.TFrame", padding=14)
        self.body.pack(fill="both", expand=True, padx=18, pady=(6, 8))
        self.lbl = ttk.Label(self.body, text=t("選一種方式開始。"), style="CardMuted.TLabel", wraplength=560, justify="left")
        self.lbl.pack(anchor="w")
        bar = ttk.Frame(self)
        bar.pack(fill="x", padx=18, pady=(0, 14))
        ttk.Button(bar, text=t("關閉"), command=self.close).pack(side="right")

        cd = self.earn.get("quiz_cooldown", 0)
        if not self.items or self.earn.get("left", 0) <= 0:
            for b in self.method_buttons:
                b.state(["disabled"])
            self.lbl.config(text=t("今天的方案裡沒有任何額度。") if not self.items else t("今天的次數已經用完了，下次重置後再來。"),
                            foreground=WARN)
        elif cd:
            self.btn_quiz.state(["disabled"])
            self.btn_bbc.state(["disabled"])
            self.btn_elllo.state(["disabled"])
            self.lbl.config(text=t("上一次測驗沒通過，{n} 分鐘後可以再考；也可以先看影片。", n=cd // 60 + 1), foreground=WARN)

    def _card(self, parent, row, col, title, desc, btn_text, cmd):
        c = ttk.Frame(parent, style="Card.TFrame", padding=(12, 8))
        c.grid(row=row, column=col, sticky="nsew", padx=(0, 6) if col == 0 else (6, 0), pady=(0, 6) if row == 0 else (6, 0))
        ttk.Label(c, text=title, style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(c, text=desc, style="CardMuted.TLabel", wraplength=420, justify="left").pack(anchor="w", pady=(2, 6))
        b = ttk.Button(c, text=btn_text, style="Accent.TButton", command=cmd)
        b.pack(anchor="w")
        return b

    def _clear_body(self):
        for w in self.body.winfo_children():
            w.destroy()

    def _target(self):
        i = self.cmb.current()
        return self.items[i] if i >= 0 else None

    # ------------------------------------------------------------ 開始
    def open(self, method: str):
        a = self._target()
        if not a:
            return
        if self.nonce and not self.started:
            self.app.call({"cmd": "earn_cancel", "nonce": self.nonce}, quiet=True)
        r = self.app.call({"cmd": "earn_open", "kind": a["kind"], "target": a["target"], "method": method})
        if not (r and r.get("ok")):
            return
        self.nonce, self.url = r["nonce"], r["url"]
        self.cmb.state(["disabled"])
        for b in self.method_buttons:
            b.state(["disabled"])
        if method == "video":
            self.btn_video.state(["!disabled"])
            self.random_video()
        elif method in ("bbc", "elllo"):
            self.lesson_method = method
            self.random_bbc()
        else:
            self.start_quiz()

    # ------------------------------------------------------------ BBC
    def random_bbc(self):
        self._clear_body()
        bbc = self.lesson_method == "bbc"
        ttk.Label(self.body, text=t("正在從 BBC 6 Minute English 隨機挑一集…") if bbc else t("正在從 ELLLO 隨機挑一課…"),
                  style="CardMuted.TLabel").pack(anchor="w")

        def work():
            try:
                from focuslock.common import send_request
                r = send_request({"cmd": "earn_" + self.lesson_method, "nonce": self.nonce}, timeout=60)
            except OSError as e:
                r = {"ok": False, "error": t("連不上引擎：{e}", e=e)}
            self.q.put(r)
        threading.Thread(target=work, daemon=True).start()
        self.after(200, self._wait_bbc)

    def _wait_bbc(self):
        try:
            r = self.q.get_nowait()
        except queue.Empty:
            if self.winfo_exists():
                self.after(200, self._wait_bbc)
            return
        self._clear_body()
        if not r.get("ok"):
            ttk.Label(self.body, text=r.get("error", t("失敗")), style="CardMuted.TLabel", foreground=WARN,
                      wraplength=560).pack(anchor="w")
            ttk.Button(self.body, text=t("再試一次"), command=self.random_bbc).pack(anchor="w", pady=8)
            return
        ep = r["episode"]
        ttk.Label(self.body, text=ep["title"], style="CardTitle.TLabel", wraplength=560, justify="left").pack(anchor="w")
        if ep.get("question"):
            ttk.Label(self.body, text=t("本週問題：{q}", q=ep['question']), style="CardMuted.TLabel", wraplength=560,
                      justify="left").pack(anchor="w", pady=(4, 0))
        if "questions" in ep:
            ttk.Label(self.body, text=(t("影片＋音訊") if ep.get('video') else t("音訊")) + t("　·　測驗 {n} 題", n=ep['questions']),
                      style="CardMuted.TLabel").pack(anchor="w", pady=(4, 0))
        row = ttk.Frame(self.body, style="CardIn.TFrame")
        row.pack(anchor="w", pady=(10, 0))
        ttk.Button(row, text=t("▶ 開始"), style="Accent.TButton", command=self.watch).pack(side="left")
        ttk.Button(row, text=t("換一集") if self.lesson_method == "bbc" else t("換一課"),
                   command=self.random_bbc).pack(side="left", padx=8)

    # ------------------------------------------------------------ 影片
    def random_video(self):
        self._clear_body()
        ttk.Label(self.body, text=t("正在隨機挑選 5～15 分鐘的影片…"), style="CardMuted.TLabel").pack(anchor="w")
        self.btn_video.state(["disabled"])

        def work():
            import time
            time.sleep(1.0)              # 等引擎把 YouTube 從 hosts 暫時放行
            try:
                from focuslock.common import send_request
                r = send_request({"cmd": "earn_random", "nonce": self.nonce}, timeout=60)
            except OSError as e:
                r = {"ok": False, "error": t("連不上引擎：{e}", e=e)}
            self.q.put(r)
        threading.Thread(target=work, daemon=True).start()
        self.after(200, self._wait_video)

    def _wait_video(self):
        try:
            r = self.q.get_nowait()
        except queue.Empty:
            if self.winfo_exists():
                self.after(200, self._wait_video)
            return
        self._clear_body()
        if not r.get("ok"):
            ttk.Label(self.body, text=r.get("error", t("失敗")), style="CardMuted.TLabel", foreground=WARN,
                      wraplength=560).pack(anchor="w")
            ttk.Button(self.body, text=t("再試一次"), command=self.random_video).pack(anchor="w", pady=8)
            return
        v = r["video"]
        ttk.Label(self.body, text=v["title"], style="CardTitle.TLabel", wraplength=560, justify="left").pack(anchor="w")
        ttk.Label(self.body, text=f"{v['channel']}　·　{mmss(v['length'])}", style="CardMuted.TLabel").pack(anchor="w", pady=(2, 10))
        row = ttk.Frame(self.body, style="CardIn.TFrame")
        row.pack(anchor="w")
        self.btn_watch = ttk.Button(row, text=t("▶ 開始觀看"), style="Accent.TButton", command=self.watch)
        self.btn_watch.pack(side="left")
        ttk.Button(row, text=t("換一部"), command=self.random_video).pack(side="left", padx=8)

    def watch(self):
        self.started = True
        webbrowser.open(self.url)
        self._clear_body()
        ttk.Label(self.body, text=t("已在瀏覽器開啟播放頁。"), style="CardTitle.TLabel").pack(anchor="w")
        ttk.Label(self.body, text=t("完成後會自動加時，這個視窗可以關掉了。BBC / ELLLO 聽完後，測驗會直接出現在播放頁上。"
                                    "播放期間只有播放頁能看 YouTube，其他 YouTube 分頁仍會被封鎖。"),
                  style="CardMuted.TLabel", wraplength=560, justify="left").pack(anchor="w", pady=(4, 0))

    # ------------------------------------------------------------ 測驗
    def start_quiz(self):
        r = self.app.call({"cmd": "quiz_start", "nonce": self.nonce})
        if not (r and r.get("ok")):
            return
        self.started = True
        self.questions = r["questions"]
        self.picks = [-1] * len(self.questions)
        self.i = 0
        self.show_question()

    def show_question(self):
        self._clear_body()
        q = self.questions[self.i]
        n = len(self.questions)
        top = ttk.Frame(self.body, style="CardIn.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text=t("第 {i} / {n} 題", i=self.i + 1, n=n), style="CardMuted.TLabel").pack(side="left")
        pb = ttk.Progressbar(top, maximum=n, value=self.i, length=200, style="Accent.Horizontal.TProgressbar")
        pb.pack(side="right")
        ttk.Label(self.body, text=q["prompt"], style="CardTitle.TLabel", wraplength=560, justify="left").pack(anchor="w", pady=(12, 8))
        self.var = tk.IntVar(value=self.picks[self.i])
        for k, opt in enumerate(q["options"]):
            ttk.Radiobutton(self.body, text=opt, value=k, variable=self.var, style="Card.TRadiobutton",
                            command=self._picked).pack(anchor="w", pady=3)
        nav = ttk.Frame(self.body, style="CardIn.TFrame")
        nav.pack(fill="x", pady=(14, 0))
        if self.i > 0:
            ttk.Button(nav, text=t("上一題"), command=lambda: self._go(-1)).pack(side="left")
        last = self.i == n - 1
        self.btn_next = ttk.Button(nav, text=t("交卷") if last else t("下一題"), style="Accent.TButton",
                                   command=self.submit if last else (lambda: self._go(1)))
        self.btn_next.pack(side="right")
        self.btn_next.state(["!disabled"] if self.picks[self.i] >= 0 else ["disabled"])

    def _picked(self):
        self.picks[self.i] = self.var.get()
        self.btn_next.state(["!disabled"])

    def _go(self, d):
        self.i += d
        self.show_question()

    def submit(self):
        r = self.app.call({"cmd": "quiz_submit", "nonce": self.nonce, "answers": self.picks})
        if not (r and r.get("ok")):
            return
        res = r["result"]
        self.nonce = None
        self._clear_body()
        if res["passed"]:
            head, color = t("通過！{correct} / {total} 題，{target} 今天 +{bonus} 分鐘。", correct=res['correct'], total=res['total'],
                                target=res['target'], bonus=res['bonus']), OK
        elif res["too_fast"]:
            head, color = t("答得太快了（平均每題不到 3 秒），這次不算。10 分鐘後可以再考。"), WARN
        else:
            head, color = t("答對 {correct} / {total} 題，需要 {need} 題。10 分鐘後可以再考。", correct=res['correct'],
                                total=res['total'], need=res['need']), WARN
        ttk.Label(self.body, text=head, style="CardTitle.TLabel", foreground=color, wraplength=560,
                  justify="left").pack(anchor="w")
        wrong = [x for x in res["review"] if x["pick"] != x["answer"]]
        if wrong:
            ttk.Label(self.body, text=t("答錯的單字："), style="CardMuted.TLabel").pack(anchor="w", pady=(10, 2))
            box = tk.Text(self.body, height=8, wrap="word", relief="flat", bg=COLORS["card"], fg=COLORS["text"],
                          font=(FONT, 10))
            for x in wrong:
                box.insert("end", t("• {word}：{definition}", word=x['word'], definition=x['definition']) + "\n")
            box.config(state="disabled")
            box.pack(fill="both", expand=True)
        self.app.render()

    def close(self):
        if self.nonce and not self.started:
            self.app.call({"cmd": "earn_cancel", "nonce": self.nonce}, quiet=True)   # 沒開始就取消，YouTube 立刻恢復封鎖
        elif self.nonce and getattr(self, "questions", None):
            self.app.call({"cmd": "earn_cancel", "nonce": self.nonce}, quiet=True)   # 測驗做到一半關掉 = 放棄
        self.destroy()

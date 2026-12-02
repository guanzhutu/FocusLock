"""看教學影片換額度：讀取 YouTube 頻道的影片清單（公開的 RSS，不需要 API key）。"""
from __future__ import annotations

import urllib.request
import xml.etree.ElementTree as ET

FEED = "https://www.youtube.com/feeds/videos.xml?channel_id={}"
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}

# 播放期間要暫時從 hosts 放行的網域（播放器、影片、縮圖）。最上層的 YouTube 分頁仍會被小幫手擋下。
EARN_HOSTS = ["youtube.com", "youtube-nocookie.com", "ytimg.com", "googlevideo.com", "ggpht.com"]


def parse_feed(xml_bytes: bytes, include_shorts: bool = False) -> list[dict]:
    root = ET.fromstring(xml_bytes)
    out = []
    for e in root.findall("a:entry", NS):
        vid = e.findtext("yt:videoId", "", NS)
        link = e.find("a:link", NS)
        href = link.get("href", "") if link is not None else ""
        if not vid or ("/shorts/" in href and not include_shorts):   # Shorts 太短，不能拿來換額度
            continue
        out.append({"id": vid, "title": e.findtext("a:title", "", NS),
                    "published": e.findtext("a:published", "", NS)[:10]})
    return out


def fetch_videos(channel_id: str, timeout: float = 10.0) -> list[dict]:
    """回傳頻道最新的一般影片 [{"id", "title", "published"}]（不含 Shorts，新到舊）。"""
    req = urllib.request.Request(FEED.format(channel_id), headers={"User-Agent": "FocusLock"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse_feed(r.read())


def video_length(video_id: str, timeout: float = 10.0) -> int:
    """從影片頁面讀影片長度（秒）；讀不到回傳 0。"""
    import re
    req = urllib.request.Request("https://www.youtube.com/watch?v=" + video_id,
                                 headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        html = r.read().decode("utf-8", "ignore")
    m = re.search(r'"lengthSeconds":"(\d+)"', html)
    return int(m.group(1)) if m else 0


def pick_random(channels: list[dict], min_s: int, max_s: int, tries: int = 8, rng=None) -> dict | None:
    """從各頻道最新的一般影片隨機挑一部長度在 [min_s, max_s] 秒之間的。回傳 {"id","title","length","channel"}。"""
    import random
    rng = rng or random.Random()
    pool = []
    for ch in channels:
        try:
            pool += [dict(v, channel=ch.get("name", "")) for v in fetch_videos(ch["id"])]
        except Exception:
            continue
    rng.shuffle(pool)
    for v in pool[:tries]:
        try:
            n = video_length(v["id"])
        except Exception:
            continue
        if min_s <= n <= max_s:
            return dict(v, length=n)
    return None


# ---------------------------------------------------------------- BBC Learning English：6 Minute English
BBC = "https://www.bbc.co.uk"
BBC_INDEX = BBC + "/learningenglish/english/features/6-minute-english"


def _get(url: str, timeout: float = 15.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def _text(fragment: str) -> str:
    import html
    import re
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def bbc_episode_paths() -> list[str]:
    import re
    page = _get(BBC_INDEX)
    return list(dict.fromkeys(re.findall(r'href="(/learningenglish/english/features/6-minute-english_[^"]+/ep-\d+)"', page)))


def parse_bbc_episode(page: str, url: str = "") -> dict:
    """從一集的網頁抓出：標題、mp3、本週問題（含選項與答案，答案抓不到則 None）、重點單字。"""
    import re
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    title = _text(title.group(1)).replace("BBC Learning English - 6 Minute English / ", "") if title else ""
    mp3 = re.search(r'https?://[^"\']+?_download[^"\']*?\.mp3|https?://downloads\.bbc\.co\.uk/[^"\']+?\.mp3', page)
    out = {"title": title, "url": url, "mp3": mp3.group(0) if mp3 else "", "question": "", "options": [],
           "vocab": [], "transcript": ""}

    q = re.search(r"(?is)This week.s question\s*</h3>(.*?)<h3", page)
    if q:
        paras = [_text(p) for p in re.findall(r"(?is)<p>(.*?)</p>", q.group(1))]
        opts_html = next((p for p in re.findall(r"(?is)<p>(.*?)</p>", q.group(1)) if re.search(r"(?i)\ba\)", _text(p))), "")
        if paras and opts_html:
            out["question"] = paras[0]
            parts = re.split(r"(?i)<br\s*/?>", opts_html)
            opts = []
            for p in parts:
                t = _text(p)
                m = re.match(r"(?i)^([abc])\)\s*(.+)$", t)
                if m:
                    opts.append(re.sub(r"(?i)\s*(or|\?)\s*$", "", m.group(2)).strip())
            if len(opts) == 3:
                out["options"] = opts

    v = re.search(r"(?is)<h3>\s*Vocabulary\s*</h3>(.*)", page)
    if v:
        # 單字區塊後面直接接逐字稿（主持人名字也是粗體），所以要在 TRANSCRIPT 之前切斷
        block = re.split(r"TRANSCRIPT|Note: This is not a word-for-word|<h3", v.group(1))[0]
        for ch in re.split(r"(?i)<strong>", block)[1:]:
            term_html, _, rest = ch.partition("</strong>")
            term = _text(term_html).strip(" :")
            definition = _text(re.split(r"(?i)<strong>", rest)[0])
            if term and definition and len(definition) > 3 and len(term) <= 60:
                out["vocab"].append((term, definition))

    # 逐字稿（給填空題用）：TRANSCRIPT 到頁尾之前；拿掉 <script>
    clean = re.sub(r"(?is)<script.*?</script>|<style.*?</style>", " ", page)
    t = _text(clean)
    i = t.find("TRANSCRIPT")
    tr = t[i + len("TRANSCRIPT"):] if i >= 0 else ""
    ends = [x for x in (tr.find("Latest 6 Minute English"), tr.find("Copyright ©")) if x > 0]
    out["transcript"] = tr[:min(ends)] if ends else tr
    out["options"] = [re.sub(r"[\s?,]*(?:or)?[\s?,]*$", "", o) for o in out["options"]]
    out["transcript_lines"] = transcript_lines(clean)
    return out


def transcript_lines(page: str) -> list[list[str]]:
    """逐字稿依說話者分段：[[說話者, 內容], ...]。網頁格式是 <strong>Neil</strong> 後面接這個人說的話。"""
    import re
    i = page.find("TRANSCRIPT")
    if i < 0:
        return []
    html = page[i + len("TRANSCRIPT"):]
    for stop in ("Latest 6 Minute English", "Copyright ©", "<footer"):
        j = html.find(stop)
        if j > 0:
            html = html[:j]
    # 說話者的名字是粗體而且後面「馬上換行」：<strong>Phil</strong><br />Hello…
    # 句子中間的粗體（重點單字，例如 quite <strong>a long time coming</strong>, hasn't it）不是名字
    # 兩種寫法：<strong>Phil</strong><br /> 或 <strong>Phil<br /></strong>
    rx = re.compile(r"(?is)<strong>([^<]{1,40})</strong>\s*<br\s*/?>|<strong>([^<]{1,40})<br\s*/?>\s*</strong>")
    marks = list(rx.finditer(html))
    lines = []
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(html)
        speaker = _text(m.group(1) or m.group(2)).strip(" :")
        said = _text(html[m.end():end])
        if said:
            lines.append([speaker, said])
    if not lines:
        t = _text(html)
        return [["", t]] if t else []
    lines = [ln for ln in lines if not ln[1].lower().startswith("note: this is not a word-for-word")]
    return lines[:200]


def cloze_sentences(transcript: str, vocab: list[tuple[str, str]], limit: int = 4, rng=None) -> list[dict]:
    """從逐字稿挑出用到重點單字的句子，把單字挖空。不用「複習單字」那一段（那裡直接講了解釋）。"""
    import random
    import re
    rng = rng or random.Random()
    body = re.split(r"(?i)recap the vocabulary|let.s recap|time to recap", transcript)[0]
    sentences = re.split(r"(?<=[.!?…])\s+", body)
    out, used = [], set()
    terms = [t for t, _ in vocab]
    order = list(range(len(terms)))
    rng.shuffle(order)
    for k in order:
        term = terms[k]
        main = term.split("/")[0].strip()                     # "CV/curriculum vitae" → "CV"
        # "put (someone) at ease" → 中間的 (someone) 可以是任何一兩個字，但整個片語都要出現
        pieces = re.split(r"\s*\((?:someone|something|somebody|sb|sth)\)\s*", main)
        if len("".join(pieces)) < 3:
            continue
        rx = r"\s+[\w']+(?:\s+[\w']+)?\s+".join(re.escape(p) for p in pieces if p)
        pat = re.compile(r"(?i)\b" + rx + r"\b")
        cands = [s for s in sentences if pat.search(s) and 40 <= len(s) <= 220]
        if cands and main.lower() not in used:
            s = rng.choice(cands)
            out.append({"sentence": pat.sub("_____", s, count=1), "answer": term})
            used.add(main.lower())
        if len(out) >= limit:
            break
    return out


def pick_bbc_episode(rng=None, tries: int = 5) -> dict | None:
    """隨機挑一集：要有 mp3、至少 4 個重點單字。"""
    import random
    rng = rng or random.Random()
    paths = bbc_episode_paths()
    rng.shuffle(paths)
    for path in paths[:tries]:
        try:
            ep = parse_bbc_episode(_get(BBC + path), BBC + path)
        except Exception:
            continue
        if ep["mp3"] and len(ep["vocab"]) >= 4:
            return ep
    return None


# ---------------------------------------------------------------- ELLLO（elllo.org）：影片 / 音檔 + 逐字稿 + 官方測驗
ELLLO_LEVELS = ("A1", "A2", "B1", "B2", "C1")
ELLLO_SKIP_LEVELS = ("A1", "A2")                     # 太簡單，不拿來換時間
ELLLO_INDEX = "https://elllo.org/levels/{}-English-Lessons/index.html"
# 舊的總表（archive）沒有標等級，所以不用；課程頁本身也沒寫等級，只能看它被列在哪個等級的清單裡。


def _elllo_links(page: str, base: str) -> list[str]:
    import re
    from urllib.parse import urljoin
    out: list[str] = []
    for h in re.findall(r'href="([^"#]+\.htm)"', page):
        u = urljoin(base, h)
        path = u.split("elllo.org", 1)[-1]
        if path.count("/english/") > 1:              # 網站上少數重複路徑的壞連結
            continue
        if re.search(r"^/english/\d+/\d+[^/]*\.htm$|^/video/[A-C]\d\w*/[^/]+\.htm$", path) and u not in out:
            out.append(u)
    return out


def filter_elllo_levels(pages: dict[str, str], skip=ELLLO_SKIP_LEVELS) -> list[str]:
    """pages: 等級 → 那個等級清單頁的 HTML。只留下要的等級裡的課，扣掉也出現在 A1/A2 清單上的
    （每個等級頁的側欄都有幾個相同的推薦連結，也會一起被扣掉）。"""
    import re
    keep: list[str] = []
    drop: set[str] = set()
    for lv, page in pages.items():
        links = _elllo_links(page, ELLLO_INDEX.format(lv))
        if lv in skip:
            drop.update(links)
        else:
            keep += [u for u in links if u not in keep]
    return [u for u in keep if u not in drop and not re.search(r"/video/A\d", u)]


def elllo_lesson_urls(skip=ELLLO_SKIP_LEVELS) -> list[str]:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(len(ELLLO_LEVELS)) as ex:
        got = dict(zip(ELLLO_LEVELS, ex.map(lambda lv: _try_get(ELLLO_INDEX.format(lv)), ELLLO_LEVELS)))
    if any(got[lv] is None for lv in skip):          # 讀不到 A1/A2 清單就沒辦法確定要扣掉哪些，這次先不選
        return []
    return filter_elllo_levels({lv: p for lv, p in got.items() if p is not None}, skip)


def _try_get(url: str):
    try:
        return _get(url)
    except Exception:
        return None


def parse_elllo_quiz(js: str) -> list[dict]:
    """ELLLO 的測驗檔：questions[i] = "1) ..."; choices[i][j] = "a) ..."; answers[i] = 1;"""
    import re
    qs: dict[int, dict] = {}
    for i, q in re.findall(r'questions\[(\d+)\]\s*=\s*"(.*?)";', js):
        qs.setdefault(int(i), {})["prompt"] = re.sub(r"^\s*\d+\)\s*", "", q).strip()
    for i, j, c in re.findall(r'choices\[(\d+)\]\[(\d+)\]\s*=\s*"(.*?)";', js):
        qs.setdefault(int(i), {}).setdefault("options", {})[int(j)] = re.sub(r"^\s*[a-e]\)\s*", "", c).strip()
    for i, a in re.findall(r"answers\[(\d+)\]\s*=\s*(\d+)\s*;", js):
        qs.setdefault(int(i), {})["answer"] = int(a)
    out = []
    for i in sorted(qs):
        q = qs[i]
        opts = [q.get("options", {})[k] for k in sorted(q.get("options", {}))]
        if q.get("prompt") and len(opts) >= 2 and 0 <= q.get("answer", -1) < len(opts):
            out.append({"prompt": _text(q["prompt"]), "options": [_text(o) for o in opts], "answer": q["answer"]})
    return out


def parse_elllo_lesson(page: str, url: str) -> dict:
    """一課 ELLLO：標題、音檔、Vimeo 影片、測驗檔網址、逐字稿（依說話者）。"""
    import re
    from urllib.parse import urljoin
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    title = _text(title.group(1)) if title else "ELLLO"
    src = re.search(r'(?is)<audio.*?<source[^>]+src="([^"]+\.mp3)"', page)
    vimeo = re.search(r"player\.vimeo\.com/video/(\d+)", page)
    quiz = [q for q in re.findall(r'src="([^"]*quiz[^"]*\.js)"', page) if "function" not in q]
    lines = []
    tr = re.search(r'(?is)<div class="transcript"[^>]*>(.*?)</div>', page)
    terms = []
    if tr:
        for t in re.findall(r'(?is)<span class="audionotes">(.*?)</span>', tr.group(1)):   # ELLLO 標出的重點單字
            t = _text(t).strip(" .,!?")
            if t and t.lower() not in [x.lower() for x in terms]:
                terms.append(t)
        for p in re.findall(r"(?is)<p>(.*?)</p>", tr.group(1)):
            m = re.match(r"(?is)\s*<strong>(.*?)</strong>\s*:?\s*(.*)", p)
            if m:
                lines.append([_text(m.group(1)).strip(" :"), _text(m.group(2))])
            elif _text(p):
                lines.append(["", _text(p)])
    return {"title": title, "url": url, "mp3": urljoin(url, src.group(1)) if src else "",
            "vimeo": vimeo.group(1) if vimeo else "", "quiz_js": urljoin(url, quiz[0]) if quiz else "",
            "transcript_lines": lines[:200], "terms": terms[:20]}


def pick_elllo_lesson(rng=None, tries: int = 6) -> dict | None:
    """隨機挑一課：要有影片或音檔、而且有至少 3 題的官方測驗。"""
    import random
    rng = rng or random.Random()
    urls = elllo_lesson_urls()
    rng.shuffle(urls)
    for u in urls[:tries]:
        try:
            lesson = parse_elllo_lesson(_get(u), u)
            if not (lesson["mp3"] or lesson["vimeo"]) or not lesson["quiz_js"]:
                continue
            lesson["quiz"] = parse_elllo_quiz(_get(lesson["quiz_js"]))
        except Exception:
            continue
        if len(lesson["quiz"]) >= 3:
            return lesson
    return None


def channel_has_video(channels: list[dict], video_id: str) -> dict | None:
    """影片是不是在指定頻道的最新清單裡；是的話回傳該影片資料（含 channel 名稱）。"""
    for ch in channels:
        try:
            for v in fetch_videos(ch["id"]):
                if v["id"] == video_id:
                    return dict(v, channel=ch.get("name", ""))
        except Exception:
            continue
    return None

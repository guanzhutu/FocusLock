"""國定假日（台灣、美國），只用標準函式庫、不用連網。

台灣：依 2025 年修正的《紀念日及節日實施條例》與人事總處的放假規則：
* 放假日逢星期六 → 前一個上班日補假；逢星期日 → 下一個上班日補假（「補假不補班」，沒有補班日）。
* 春節（除夕前一日～初三）遇到週末 → 春節之後補假。
* 兒童節和清明節同一天 → 兒童節提前一天。
* 農曆節日（春節、端午、中秋）和清明節用內建對照表，目前到 2035 年；之後的年份只算國曆的假日。
美國：聯邦假日（federal holidays），逢星期六在星期五放、逢星期日在星期一放。
"""
from __future__ import annotations

from datetime import date, timedelta

COUNTRIES = ("TW", "US")

# 農曆初一（春節）、端午、中秋、清明
_LUNAR = {
    2026: ("02-17", "06-19", "09-25", "04-05"),
    2027: ("02-06", "06-09", "09-15", "04-05"),
    2028: ("01-26", "05-28", "10-03", "04-04"),
    2029: ("02-13", "06-16", "09-22", "04-04"),
    2030: ("02-03", "06-05", "09-12", "04-05"),
    2031: ("01-23", "06-24", "10-01", "04-05"),
    2032: ("02-11", "06-12", "09-19", "04-04"),
    2033: ("01-31", "06-01", "09-08", "04-04"),
    2034: ("02-19", "06-20", "09-27", "04-05"),
    2035: ("02-08", "06-10", "09-16", "04-05"),
}
LAST_LUNAR_YEAR = max(_LUNAR)


def _d(year: int, md: str) -> date:
    return date(year, int(md[:2]), int(md[3:]))


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """某月第 n 個星期幾（n = -1 表示最後一個）；weekday 0 = 週一。"""
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _taiwan(year: int) -> dict[date, str]:
    base: list[tuple[date, str, str]] = []     # (日期, 名稱, 週末補假方向：prev / next / after_block)
    for md, name in (("01-01", "開國紀念日"), ("02-28", "和平紀念日"), ("05-01", "勞動節"),
                     ("09-28", "教師節"), ("10-10", "國慶日"), ("10-25", "臺灣光復節"),
                     ("12-25", "行憲紀念日")):
        base.append((_d(year, md), name, ""))
    lunar = _LUNAR.get(year)
    if lunar:
        cny, duanwu, midautumn, qingming = (_d(year, x) for x in lunar)
        for off, name in ((-2, "除夕前一日"), (-1, "除夕"), (0, "春節"), (1, "春節"), (2, "春節")):
            base.append((cny + timedelta(days=off), name, "block"))
        qm = qingming
        children = date(year, 4, 4) if qm != date(year, 4, 4) else date(year, 4, 3)
        base += [(children, "兒童節", ""), (qm, "清明節", ""), (duanwu, "端午節", ""), (midautumn, "中秋節", "")]
    out = {d: n for d, n, _ in base}

    def free(d: date) -> bool:
        return d.weekday() >= 5 or d in out

    # 春節：週末的那幾天在春節之後補
    block = sorted(d for d, _, k in base if k == "block")
    if block:
        d = block[-1]
        for _ in [x for x in block if x.weekday() >= 5]:
            d += timedelta(days=1)
            while free(d):
                d += timedelta(days=1)
            out[d] = "春節補假"
    # 其他：週六 → 前一個上班日，週日 → 下一個上班日
    for day, name, kind in base:
        if kind == "block" or day.weekday() < 5:
            continue
        step = -1 if day.weekday() == 5 else 1
        d = day + timedelta(days=step)
        while free(d):
            d += timedelta(days=step)
        out[d] = f"{name}補假"
    return out


def _us(year: int) -> dict[date, str]:
    fixed = [(date(year, 1, 1), "元旦"), (date(year, 6, 19), "六月節"),
             (date(year, 7, 4), "美國獨立紀念日"), (date(year, 11, 11), "退伍軍人節"),
             (date(year, 12, 25), "聖誕節")]
    out: dict[date, str] = {}
    for d, name in fixed:
        if d.weekday() == 5:
            out[d - timedelta(days=1)] = f"{name}補假"
        elif d.weekday() == 6:
            out[d + timedelta(days=1)] = f"{name}補假"
        out[d] = name
    nxt = date(year + 1, 1, 1)          # 隔年元旦逢週六 → 今年 12/31 放
    if nxt.weekday() == 5:
        out[date(year, 12, 31)] = "元旦補假"
    out[_nth_weekday(year, 1, 0, 3)] = "馬丁路德金恩紀念日"
    out[_nth_weekday(year, 2, 0, 3)] = "總統日"
    out[_nth_weekday(year, 5, 0, -1)] = "陣亡將士紀念日"
    out[_nth_weekday(year, 9, 0, 1)] = "美國勞動節"
    out[_nth_weekday(year, 10, 0, 2)] = "哥倫布日"
    out[_nth_weekday(year, 11, 3, 4)] = "感恩節"
    return out


_cache: dict[tuple[str, int], dict[date, str]] = {}


def holidays_of(country: str, year: int) -> dict[date, str]:
    key = (country, year)
    if key not in _cache:
        _cache[key] = _taiwan(year) if country == "TW" else _us(year) if country == "US" else {}
    return _cache[key]


def holiday_name(day: date | str, countries) -> str:
    """這天是哪個國家的放假日（名稱，例如「行憲紀念日 / 聖誕節」；顯示時用 holiday_label 翻譯）；不是就回 ""。
    週末本來就放假，不算（週末照週末的設定）。"""
    if isinstance(day, str):
        day = date.fromisoformat(day)
    if day.weekday() >= 5:
        return ""
    names = []
    for c in countries or ():
        n = holidays_of(c, day.year).get(day)
        if n and n not in names:
            names.append(n)
    return " / ".join(names)


def holiday_label(name: str) -> str:
    """顯示用（跟著介面語言）：「行憲紀念日 / 聖誕節」、「國慶日補假」→ 英文 "National Day (observed)"。"""
    from focuslock.i18n import t
    out = []
    for part in name.split(" / "):
        if part.endswith("補假"):
            out.append(t("{name}補假", name=t(part[:-2])))
        else:
            out.append(t(part))
    return " / ".join(out)


def upcoming(countries, start: date, n: int = 6) -> list[tuple[date, str]]:
    """從 start 起接下來 n 個平日放假日（給設定視窗看）。"""
    out, d = [], start
    for _ in range(400):
        name = holiday_name(d, countries)
        if name:
            out.append((d, name))
            if len(out) >= n:
                break
        d += timedelta(days=1)
    return out

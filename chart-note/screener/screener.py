#!/usr/bin/env python3
"""국내 주식 일봉 조건 검색기 (표준 라이브러리만 사용, 시세: 네이버 금융 공개 주소).

사용법:  python3 screener.py                 # 코스피+코스닥 전체, results.csv / results.html 저장
         python3 screener.py --limit 100     # 시총 상위 100개씩만 (빠른 확인)

결과는 '후보 목록'일 뿐 매수 신호가 아닙니다. 아래 CONFIG 숫자는 임의로 정한 기준입니다.
"""
import argparse
import csv
import html
import json
import re
import time
import urllib.request
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

Bar = namedtuple("Bar", "date open high low close volume")

CONFIG = {
    "min_value": 3_000_000_000,   # 최근 20일 평균 거래대금 하한(원)
    "early_lookback": 10,         # 정배열이 된 지 이 일수 이내
    "early_max_gap": 0.10,        # 20일선 위 이격 상한
    "early_min_gap": -0.03,       # 20일선 아래 허용 폭
    "base_gain": 0.07,            # 기준봉: 전일 대비 상승률
    "base_volume_x": 3.0,         # 기준봉: 직전 20일 평균 거래량 배수
    "base_max_age": 10,           # 기준봉 이후 눌림 최대 일수
    "pullback_volume": 0.5,       # 눌림 거래량 / 기준봉 거래량 상한
    "spike_days": 20,             # 정배열 초입: 이 일수 안에 거래량 급증이 있어야 함
    "spike_volume_x": 3.0,
    "box_days": 60,
    "box_width": 1.35,            # 박스 고가/저가 상한
    "box_volume_x": 2.0,
    "limit_up": 0.29,
}


def ma(bars, n, back=0):
    end = len(bars) - back
    if end < n:
        return None
    return sum(b.close for b in bars[end - n:end]) / n


def avg_volume(bars, end, n=20):
    part = bars[max(0, end - n):end]
    return sum(b.volume for b in part) / len(part) if part else 0


def aligned(bars, back=0):
    a, b, c = (ma(bars, n, back) for n in (5, 20, 60))
    return c is not None and a > b > c


def had_volume_spike(bars):
    return any(bars[i].volume >= CONFIG["spike_volume_x"] * avg_volume(bars, i)
               for i in range(max(1, len(bars) - CONFIG["spike_days"]), len(bars)))


def early_alignment(bars):
    """정배열 초입: 5>20>60 이 최근에 완성, 그 전 60일 안에 20<60(역배열) 구간이 있었고, 이격이 작고, 최근 거래량이 터졌다."""
    if len(bars) < 130 or not aligned(bars):
        return False
    if aligned(bars, CONFIG["early_lookback"]) or not had_volume_spike(bars):
        return False
    was_reverse = any(ma(bars, 20, k) < ma(bars, 60, k) for k in range(1, 61))
    gap = bars[-1].close / ma(bars, 20) - 1
    return was_reverse and CONFIG["early_min_gap"] <= gap <= CONFIG["early_max_gap"]


def is_base_candle(bars, i):
    """i번째 봉이 돈이 들어온 장대양봉이며 직전 60일 고가(저항)를 넘겼는가."""
    if i < 60:
        return False
    b, prev = bars[i], bars[i - 1]
    return (b.close > b.open
            and b.close / prev.close - 1 >= CONFIG["base_gain"]
            and b.volume >= CONFIG["base_volume_x"] * avg_volume(bars, i)
            and b.close > max(x.high for x in bars[i - 60:i]))


def base_candle_pullback(bars):
    """기준봉 눌림: 2~N일 전 기준봉, 이후 종가가 기준봉 시가를 지키고 거래량이 줄었다."""
    for age in range(2, CONFIG["base_max_age"] + 1):
        i = len(bars) - 1 - age
        if not is_base_candle(bars, i):
            continue
        base, after = bars[i], bars[i + 1:]
        if (all(x.close >= base.open for x in after)
                and after[-1].close <= base.close
                and after[-1].volume <= CONFIG["pullback_volume"] * base.volume):
            return True
    return False


def box_breakout(bars):
    """박스 돌파 당일: 좁은 박스 고가를 거래량을 실어 종가로 넘겼다."""
    n = CONFIG["box_days"]
    if len(bars) < n + 1:
        return False
    box, today = bars[-n - 1:-1], bars[-1]
    top, bottom = max(x.high for x in box), min(x.low for x in box)
    return (top / bottom <= CONFIG["box_width"]
            and today.close > top
            and today.volume >= CONFIG["box_volume_x"] * avg_volume(bars, len(bars) - 1))


def yang_eum_yang(bars):
    """양음양: 기준봉 → 음봉 → 당일 양봉이 음봉 몸통 절반 위에서 마감."""
    if len(bars) < 63 or not is_base_candle(bars, len(bars) - 3):
        return False
    base, down, today = bars[-3:]
    return (down.close < down.open and down.close > base.open
            and today.close > today.open
            and today.close > (down.open + down.close) / 2)


def double_bottom(bars):
    """5봉 이상 떨어진 두 저점(가격 차 7% 이내)과 그 사이 5% 이상 반등."""
    lows = [i for i in range(len(bars) - 2)
            if bars[i].low == min(x.low for x in bars[max(0, i - 2):i + 3])]
    return any(j - i >= 5
               and abs(bars[j].low / bars[i].low - 1) <= 0.07
               and max(x.high for x in bars[i:j]) >= 1.05 * max(bars[i].low, bars[j].low)
               for i in lows for j in lows if j > i)


def reclaim_broken_support(bars):
    """깬자리 재돌파(깬돌지의 단순 근사): 과거 지지 저점이 깨진 뒤 쌍바닥을 만들고 오늘 처음 종가로 되찾았다."""
    if len(bars) < 120:
        return False
    support = min(x.low for x in bars[-120:-40])
    recent = bars[-40:-1]
    broke = next((k for k, x in enumerate(recent) if x.close < support * 0.97), None)
    if broke is None:
        return False
    return (all(x.close <= support for x in recent[broke:])
            and bars[-1].close > support
            and double_bottom(bars[-40 + broke:]))


def had_limit_up(bars):
    part = bars[-250:]
    return any(b.close / a.close - 1 >= CONFIG["limit_up"] for a, b in zip(part, part[1:]))


SIGNALS = {
    "정배열초입": early_alignment,
    "기준봉눌림": base_candle_pullback,
    "박스돌파": box_breakout,
    "양음양": yang_eum_yang,
    "깬자리재돌파": reclaim_broken_support,
}


def fetch(url, tries=3):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (screener)"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=20) as res:
                return res.read()
        except OSError:
            if attempt == tries - 1:
                raise
            time.sleep(2 ** attempt)


def parse_bars(xml):
    bars = []
    for row in re.findall(r'data="([^"]+)"', xml):
        date, *nums = row.split("|")
        o, h, low, c, v = (float(x) for x in nums)
        if o > 0 and v > 0:  # 거래정지일 제외
            bars.append(Bar(date, o, h, low, c, v))
    return bars


def daily(symbol, count=400):
    url = ("https://fchart.stock.naver.com/sise.nhn?requestType=0&timeframe=day"
           f"&symbol={symbol}&count={count}")
    return parse_bars(fetch(url).decode("euc-kr", "replace"))


def listing(market, limit=None):
    stocks, page = [], 1
    while limit is None or len(stocks) < limit:
        url = f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=100"
        rows = json.loads(fetch(url))["stocks"]
        if not rows:
            break
        for r in rows:
            code, name = r["itemCode"], r["stockName"]
            common = r.get("stockEndType") == "stock" and code.endswith("0") and "스팩" not in name
            if common and r.get("tradeStopType", {}).get("name") == "TRADING":
                stocks.append((code, name, market))
        page += 1
    return stocks[:limit]


def analyze(stock):
    code, name, market = stock
    try:
        bars = daily(code)
    except OSError:
        return "error"
    if len(bars) < 130:
        return None
    value = sum(b.close * b.volume for b in bars[-20:]) / 20
    if value < CONFIG["min_value"]:
        return None
    hits = [name_ for name_, fn in SIGNALS.items() if fn(bars)]
    if not hits:
        return None
    last, prev = bars[-1], bars[-2]
    return {
        "기준일": last.date, "시장": market, "코드": code, "종목": name,
        "종가": int(last.close), "등락률%": round((last.close / prev.close - 1) * 100, 2),
        "20일평균거래대금(억)": round(value / 1e8),
        "20일선이격%": round((last.close / ma(bars, 20) - 1) * 100, 1),
        "상한가이력": "O" if had_limit_up(bars) else "",
        "신호": " ".join(hits),
    }


def market_state(symbol):
    bars = daily(symbol, 200)
    last = bars[-1].close
    above = lambda n: "위" if last > ma(bars, n) else "아래"
    return f"{symbol} {last:,.2f} ({bars[-1].date}) 20일선 {above(20)}, 120일선 {above(120)}"


def write_outputs(rows, header_lines, out):
    out.mkdir(parents=True, exist_ok=True)
    cols = ["기준일", "시장", "코드", "종목", "종가", "등락률%", "20일평균거래대금(억)",
            "20일선이격%", "상한가이력", "신호"]
    with open(out / "results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(rows)
    cells = lambda tag, vals: "<tr>" + "".join(f"<{tag}>{html.escape(str(v))}</{tag}>" for v in vals) + "</tr>"
    page = (
        '<!DOCTYPE html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>조건 검색 결과</title><style>body{font-family:sans-serif;margin:16px}table{border-collapse:collapse;font-size:14px}"
        "td,th{border:1px solid #ccc;padding:4px 8px;white-space:nowrap}th{background:#f2f2f2}div{overflow-x:auto}</style>"
        + "".join(f"<p>{html.escape(x)}</p>" for x in header_lines)
        + "<div><table>" + cells("th", cols) + "".join(cells("td", [r[c] for c in cols]) for r in rows)
        + "</table></div></html>"
    )
    (out / "results.html").write_text(page, encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description="국내 주식 일봉 조건 검색기")
    ap.add_argument("--limit", type=int, help="시장별 시총 상위 N개만")
    ap.add_argument("--out", default="output", type=Path)
    args = ap.parse_args()

    state = [market_state("KOSPI"), market_state("KOSDAQ")]
    stocks = listing("KOSPI", args.limit) + listing("KOSDAQ", args.limit)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(analyze, stocks))
    errors = results.count("error")
    rows = [r for r in results if isinstance(r, dict)]
    rows.sort(key=lambda r: (-len(r["신호"].split()), r["상한가이력"] == "", -r["20일평균거래대금(억)"]))
    header = state + [f"검사 {len(stocks)}종목, 후보 {len(rows)}종목, 시세 수신 실패 {errors}종목",
                      "후보 목록이며 매수 추천이 아닙니다. 장중 실행 시 당일 봉은 미완성입니다."]
    write_outputs(rows, header, args.out)
    print("\n".join(header))
    for name in SIGNALS:
        print(f"  {name}: {sum(name in r['신호'].split() for r in rows)}")


if __name__ == "__main__":
    main()

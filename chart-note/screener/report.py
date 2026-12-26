"""검색 결과를 캔들 차트가 달린 HTML 한 파일로 만든다."""
import datetime
import json
from pathlib import Path

PERIODS = (5, 10, 20, 60)
DAILY_BARS, WEEKLY_BARS = 250, 104  # 약 1년, 2년
HISTORY_DAYS = 850                  # 주봉 60선까지 그리는 데 필요한 일봉 수


def weekly(days):
    weeks = {}
    for b in days:
        key = datetime.datetime.strptime(b.date, "%Y%m%d").isocalendar()[:2]
        w = weeks.get(key)
        weeks[key] = b if w is None else b._replace(
            open=w.open, high=max(w.high, b.high), low=min(w.low, b.low), volume=w.volume + b.volume)
    return list(weeks.values())


def series(bars, keep):
    """[날짜, 시, 고, 저, 종, 거래량, MA5, MA10, MA20, MA60] 의 마지막 keep개."""
    def average(i, n):
        if i + 1 < n:
            return None
        return round(sum(b.close for b in bars[i + 1 - n:i + 1]) / n, 1)

    return [[b.date, *(int(x) for x in b[1:]), *(average(i, n) for n in PERIODS)]
            for i, b in enumerate(bars) if i >= len(bars) - keep]


def chart_data(days):
    return {"d": series(days, DAILY_BARS), "w": series(weekly(days), WEEKLY_BARS)}


def render(rows, header_lines):
    data = json.dumps({"header": header_lines, "rows": rows}, ensure_ascii=False, separators=(",", ":"))
    template = (Path(__file__).parent / "report.html").read_text(encoding="utf-8")
    return template.replace("__DATA__", data.replace("<", "\\u003c"))

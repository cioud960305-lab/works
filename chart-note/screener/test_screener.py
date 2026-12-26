import unittest
import screener as s


def bar(c, o=None, h=None, l=None, v=100_000, d="20260101"):
    o = c if o is None else o
    return s.Bar(d, o, max(o, c) if h is None else h, min(o, c) if l is None else l, c, v)


def flat(n, price=10_000, v=100_000):
    return [bar(price, v=v) for _ in range(n)]


class Aligned(unittest.TestCase):
    def test_fresh_alignment_after_downtrend(self):
        bars = [bar(20_000 - i * 80) for i in range(100)]          # 역배열
        bars += flat(60, 12_000)                                    # 바닥 횡보
        bars += [bar(12_000 + i * 60, v=500_000 if i == 1 else 100_000) for i in range(1, 30)]
        hits = [n for n in range(160, len(bars) + 1) if s.early_alignment(bars[:n])]
        self.assertTrue(hits)

    def test_without_volume_spike_fails(self):
        bars = [bar(20_000 - i * 80) for i in range(100)] + flat(60, 12_000)
        bars += [bar(12_000 + i * 60) for i in range(1, 30)]
        self.assertFalse(any(s.early_alignment(bars[:n]) for n in range(160, len(bars) + 1)))

    def test_collapsed_below_ma20_is_not_early(self):
        bars = [bar(20_000 - i * 80) for i in range(100)] + flat(60, 12_000)
        bars += [bar(12_000 + i * 60, v=500_000 if i == 1 else 100_000) for i in range(1, 30)]
        n = next(n for n in range(160, len(bars) + 1) if s.early_alignment(bars[:n]))
        self.assertFalse(s.early_alignment(bars[:n - 1] + [bar(10_000)]))

    def test_long_uptrend_is_not_early(self):
        self.assertFalse(s.early_alignment([bar(10_000 + i * 50) for i in range(200)]))


class BaseCandle(unittest.TestCase):
    def setup_bars(self, after):
        base = bar(11_500, o=10_000, v=1_000_000)
        return flat(130) + [base] + after

    def test_quiet_pullback_holding_open(self):
        after = [bar(11_200, o=11_400, v=200_000), bar(10_900, o=11_100, v=150_000)]
        self.assertTrue(s.base_candle_pullback(self.setup_bars(after)))

    def test_newer_broken_candle_does_not_hide_older_one(self):
        after = [bar(11_200, v=100_000), bar(12_500, o=11_100, v=1_000_000),
                 bar(11_000, o=12_400, v=200_000), bar(11_000, v=200_000)]
        self.assertTrue(s.base_candle_pullback(self.setup_bars(after)))

    def test_close_below_base_open_fails(self):
        after = [bar(9_800, o=11_400, v=200_000), bar(10_900, o=9_900, v=150_000)]
        self.assertFalse(s.base_candle_pullback(self.setup_bars(after)))


class Box(unittest.TestCase):
    def test_breakout_with_money(self):
        self.assertTrue(s.box_breakout(flat(130) + [bar(10_600, o=10_000, v=500_000)]))

    def test_breakout_without_volume_fails(self):
        self.assertFalse(s.box_breakout(flat(130) + [bar(10_600, o=10_000, v=100_000)]))


class YangEumYang(unittest.TestCase):
    def test_reclaims_half_of_down_candle(self):
        bars = flat(130) + [bar(11_500, o=10_000, v=1_000_000), bar(11_100, o=11_500),
                            bar(11_400, o=11_100)]
        self.assertTrue(s.yang_eum_yang(bars))

    def test_below_half_fails(self):
        bars = flat(130) + [bar(11_500, o=10_000, v=1_000_000), bar(11_100, o=11_500),
                            bar(11_200, o=11_100)]
        self.assertFalse(s.yang_eum_yang(bars))


class Reclaim(unittest.TestCase):
    def test_first_close_back_above_after_double_bottom(self):
        w = [9_500, 9_200, 9_000, 9_300, 9_600, 9_800, 9_600, 9_300, 9_050, 9_300, 9_600]
        bars = flat(130) + [bar(c) for c in w] + [bar(10_100, o=9_600)]
        self.assertTrue(s.reclaim_broken_support(bars))

    def test_single_bottom_fails(self):
        v = [9_600, 9_400, 9_200, 9_000, 9_200, 9_400, 9_600, 9_800]
        bars = flat(130) + [bar(c) for c in v] + [bar(10_100, o=9_800)]
        self.assertFalse(s.reclaim_broken_support(bars))

    def test_never_broken_fails(self):
        self.assertFalse(s.reclaim_broken_support(flat(150)))


class Misc(unittest.TestCase):
    def test_too_many_fetch_failures_is_unreliable(self):
        self.assertTrue(s.unreliable(total=0, errors=0))
        self.assertTrue(s.unreliable(total=2000, errors=101))
        self.assertFalse(s.unreliable(total=2000, errors=100))

    def test_limit_up_history(self):
        self.assertTrue(s.had_limit_up(flat(10) + [bar(13_000)]))
        self.assertFalse(s.had_limit_up(flat(20)))

    def test_parse_skips_halted_days(self):
        xml = '<item data="20261223|0|0|0|100|0" /><item data="20261224|1|3|1|2|5" />'
        self.assertEqual([b.date for b in s.parse_bars(xml)], ["20261224"])


if __name__ == "__main__":
    unittest.main()

import unittest
import report
from screener import Bar


def bar(date, o, h, l, c, v=10):
    return Bar(date, o, h, l, c, v)


class Weekly(unittest.TestCase):
    def test_groups_by_calendar_week(self):
        days = [bar("20261217", 1, 5, 1, 4), bar("20261218", 4, 6, 3, 5),
                bar("20261221", 7, 9, 6, 8), bar("20261222", 8, 12, 2, 3)]
        self.assertEqual(report.weekly(days), [bar("20261218", 1, 6, 1, 5, 20),
                                               bar("20261222", 7, 12, 2, 3, 20)])


class Series(unittest.TestCase):
    def test_moving_averages_use_history_before_the_window(self):
        days = [bar(f"2026{i:04d}", i, i, i, i) for i in range(1, 71)]
        rows = report.series(days, 3)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[-1][6:], [68, 65.5, 60.5, 40.5])   # 5, 10, 20, 60

    def test_average_is_empty_until_enough_bars(self):
        rows = report.series([bar("20260101", 1, 1, 1, 1)], 5)
        self.assertEqual(rows[0][6:], [None, None, None, None])


class Page(unittest.TestCase):
    def test_embedded_data_cannot_close_the_script(self):
        page = report.render([{"종목": "</script><b>"}], ["머리말"])
        self.assertNotIn("</script><b>", page)


if __name__ == "__main__":
    unittest.main()

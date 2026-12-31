import unittest
from when import next_times as nt


def days(rule, after, n, closed=()): return [x[5:10] for x in nt('0 9 ' + rule, after + ' 00:00', n, closed)]


class T(unittest.TestCase):
    def bad(self, text, rule):
        with self.assertRaises(ValueError) as e: nt(rule, '2026-01-01 00:00', 1)
        self.assertEqual(str(e.exception), text)
    def test_strictly_later(s): s.assertEqual(nt('0 9 * * *', '2026-01-01 09:00', 1), ['2026-01-02 09:00'])
    def test_step_from_range_start(s): s.assertEqual([x[11:13] for x in nt('0 9-17/3 * * *', '2026-01-01 00:00', 3)], ['09', '12', '15'])
    def test_wrap(s): s.assertEqual([x[11:13] for x in nt('0 22-2 * * *', '2026-01-01 00:30', 6)], ['01', '02', '22', '23', '00', '01'])
    def test_wrap_with_step(s): s.assertEqual([x[11:13] for x in nt('0 22-4/3 * * *', '2026-01-01 00:30', 4)], ['01', '04', '22', '01'])
    def test_names_wrap(s): s.assertEqual(days('* * Sat-mon', '2026-01-01', 4), ['01-03', '01-04', '01-05', '01-10'])
    def test_month_names(s): s.assertEqual(days('1 NOV-jan *', '2026-01-02', 3), ['11-01', '12-01', '01-01'])
    def test_monday_is_one(s): s.assertEqual(days('* * 1,7', '2026-01-01', 3), ['01-04', '01-05', '01-11'])
    def test_both_days_must_match(s): s.assertEqual(days('13 * fri', '2026-01-01', 3), ['02-13', '03-13', '11-13'])
    def test_last_day(s): s.assertEqual(days('L * *', '2028-01-31', 3), ['01-31', '02-29', '03-31'])
    def test_before_last(s): s.assertEqual(days('L-3,1 * *', '2026-02-02', 3), ['02-25', '03-01', '03-28'])
    def test_near_saturday_sunday(s): s.assertEqual(days('15W 8,11 *', '2026-01-01', 2), ['08-14', '11-16'])
    def test_near_stays_in_month(s): s.assertEqual(days('1W 8 *', '2026-01-01', 1) + days('31W 5 *', '2026-01-01', 1), ['08-03', '05-29'])
    def test_near_closed_and_tie(s): s.assertEqual(days('14W 1 *', '2026-01-01', 1, ['2026-01-14']), ['01-13'])
    def test_near_missing_day(s): s.assertEqual(days('30W 2,4 *', '2026-01-01', 1), ['04-30'])
    def test_second_and_last_friday(s): s.assertEqual(days('* * fri#2,FRI#L', '2026-01-01', 4), ['01-09', '01-30', '02-13', '02-27'])
    def test_fifth(s): s.assertEqual(days('* * fri#5', '2026-01-01', 2), ['01-30', '05-29'])
    def test_from_until(s): s.assertEqual(days('* * * ; until = 2026-01-04;from=2026-01-03', '2026-01-01', 9), ['01-03', '01-04'])
    def test_every_second_week(s): s.assertEqual(days('* * mon,sun; every=2w; from=2026-01-07', '2026-01-01', 4), ['01-11', '01-19', '01-25', '02-02'])
    def test_closed_skip(s): s.assertEqual(days('* * *', '2026-01-01', 2, ['2026-01-01', '2026-01-03']), ['01-02', '01-04'])
    def test_closed_run(s): s.assertEqual(days('* * *;closed=run', '2026-01-01', 2, ['2026-01-01']), ['01-01', '01-02'])
    def test_closed_next_twice_and_once(s): s.assertEqual(days('1-3 1 *;closed=next', '2026-01-01', 9, ['2026-01-01', '2026-01-02', '2027-01-01'])[:3], ['01-03', '01-02', '01-03'])
    def test_moved_past_until(s): s.assertEqual(days('* * *;closed=next;until=2026-01-02', '2026-01-02', 9, ['2026-01-02', '2026-01-03']), ['01-04'])
    def test_moved_from_before(s): s.assertEqual(nt('0 9 5 1 *;closed=next', '2026-01-05 12:00', 1, ['2026-01-05']), ['2026-01-06 09:00'])
    def test_moved_every_uses_old_day(s): s.assertEqual(days('* * sun;every=2w;from=2026-01-05;closed=next', '2026-01-06', 2, ['2026-01-11']), ['01-12', '01-25'])
    def test_five_years(s): s.assertEqual(nt('0 0 30 2 *', '2026-01-01 00:00', 1), []); s.assertEqual(len(nt('0 0 29 2 *', '2026-01-01 00:00', 5)), 1)
    def test_fields_named(s):
        s.bad('bad minute: 5,', '5, 25 * * *'); s.bad('bad day: 0W', '0 0 0W * *'); s.bad('bad weekday: 0', '0 0 * * 0'); s.bad('bad hour: */0', '0 */0 * * *'); s.bad('bad weekday: fri#6', '0 0 * * fri#6')
    def test_clauses_named(s):
        s.bad('bad clause: every=2w', '0 0 * * *; every=2w '); s.bad('bad clause: from=2026-02-30', '0 0 * * *;from=2026-02-30'); s.bad('bad clause: closed=run', '0 0 * * *;closed=skip; closed=run'); s.bad('bad clause: every=0w', '0 0 * * *;from=2026-01-01;every=0w')
    def test_rule_named_and_order(s): s.bad('bad rule: 0 0 * *', ' 0 0 * * ;x'); s.bad('bad month: 13', '0 0 * 13 *;x=1')

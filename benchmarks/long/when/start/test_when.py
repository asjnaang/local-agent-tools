import unittest
from when import next_times


class Shown(unittest.TestCase):
    def test_every_quarter(self):
        self.assertEqual(next_times('*/15 9 * * *', '2026-01-01 09:20', 3), ['2026-01-01 09:30', '2026-01-01 09:45', '2026-01-02 09:00'])

    def test_error(self):
        with self.assertRaisesRegex(ValueError, '^bad hour: 24$'):
            next_times('0 24 * * *', '2026-01-01 00:00', 1)


if __name__ == '__main__':
    unittest.main()

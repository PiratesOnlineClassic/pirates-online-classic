import unittest

from ios_game_uikit import CGRect, UIEdgeInsets, edge_fractions


class EdgeFractionsTests(unittest.TestCase):
    def test_landscape_notch_insets_become_fractions(self):
        fractions = edge_fractions(UIEdgeInsets(0, 47, 21, 47), CGRect(0, 0, 926, 428))
        for actual, expected in zip(fractions, (0.0, 47 / 926, 21 / 428, 47 / 926)):
            self.assertAlmostEqual(actual, expected)

    def test_missing_or_empty_bounds_return_none(self):
        self.assertIsNone(edge_fractions(None, CGRect(0, 0, 926, 428)))
        self.assertIsNone(edge_fractions(UIEdgeInsets(0, 47, 21, 47), CGRect(0, 0, 0, 0)))


if __name__ == "__main__":
    unittest.main()

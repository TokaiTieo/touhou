"""Every place and alternate future offers a genuine pair of route choices."""

from itertools import product
from unittest import TestCase

from backend.services.waymarks import folding, ledger


def solution(chart, mode):
    # A traveller can solve a chart by looking at adjacent heights alone.
    path = []
    height = chart["gate"]
    for i, strip in enumerate(chart["columns"]):
        step = next(n for n, piece in enumerate(strip)
                    if piece["left"] == height and (i or piece.get("mode") == mode))
        path.append(step)
        height = strip[step]["right"]
    return path


class FoldTests(TestCase):
    def test_every_chart_has_exactly_two_complete_unambiguous_paths(self):
        seen = set()
        for ref in ledger.KNOWN:
            for pick in (0, 1):
                board = folding.diagram(ref, pick)
                self.assertEqual(folding.diagram(ref, pick), board)
                seen.add(str(board))
                results = []
                for path in product(range(3), repeat=5):
                    try:
                        kind = folding.trace(board, list(path))
                    except ValueError:
                        continue
                    results.append(kind)
                    self.assertGreaterEqual(sum(bool(k) for k in path), 2)
                    self.assertEqual(solution(board, kind), list(path))
                self.assertCountEqual(results, ("wind", "shade"))
        self.assertEqual(len(seen), len(ledger.KNOWN) * 2)

    def test_solved_first_strip_is_not_a_pass_and_numbers_must_be_exact(self):
        board = folding.diagram("touhou_rift.0", 0)
        right = solution(board, "wind")
        for invalid in (None, "wind", [], right[:-1], right + [2], [True] * 5,
                        [float(right[0]), *right[1:]], [*right[:4], -1], [3] * 5):
            with self.assertRaises(ValueError):
                folding.trace(board, invalid)
        for i in range(5):
            wrong = right.copy()
            wrong[i] = (wrong[i] + 1) % 3
            with self.assertRaises(ValueError):
                folding.trace(board, wrong)

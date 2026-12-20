import unittest

from backend.services.lantern.crossing import CHARTS, crossing_board, trace_crossing


def solutions(board):
    """Exhaust every legal trail, including dead ends, on a bounded chart."""
    grid = "".join(board["rows"])
    width = len(board["rows"][0])
    stack = [[grid.index("S")]]
    while stack:
        path = stack.pop()
        result = trace_crossing(board, path)
        if result.finished:
            yield path, result
            continue
        pos = path[-1]
        for target in (pos + 1, pos - 1, pos + width, pos - width):
            if (target not in path and 0 <= target < len(grid) and grid[target] != "#"
                    and abs(pos % width - target % width) <= 1):
                if grid[target] == "G" and result.lamps < board["lamps"]:
                    continue
                if result.fire >= 1 + int(grid[target] == "~" and not result.wards):
                    stack.append([*path, target])


class CrossingTests(unittest.TestCase):
    def test_both_guides_can_complete_every_map_with_or_without_the_letter(self):
        self.assertGreaterEqual(len(CHARTS), 14)
        for index, (_, _, rows) in enumerate(CHARTS):
            grid = "".join(rows)
            self.assertEqual(len(set(map(len, rows))), 1)
            self.assertTrue(set(grid) <= set("SGom~+#."))
            self.assertEqual([grid.count(cell) for cell in "SGm"], [1, 1, 1])
            self.assertIn(grid.count("o"), (2, 3))
            for guide in ("paper", "spark"):
                for mirrored in (False, True):
                    with self.subTest(index=index, guide=guide, mirrored=mirrored):
                        board = crossing_board(index, guide, mirrored)
                        paths = list(solutions(board))
                        self.assertEqual({step.letter for _, step in paths}, {False, True})
                        self.assertGreaterEqual(sum(not result.letter for _, result in paths), 2)
                        self.assertTrue(all(step.fire >= 0 and step.lamps == board["lamps"] for _, step in paths))

    def test_no_corner_cuts_teleports_reused_fire_or_early_escape(self):
        board = {"rows": ["S+o", "m#G", "~o."], "fire": 6, "wards": 0, "ember": 3, "lamps": 2}
        for path in ([], [1], [0, -1], [0, True], [0, 3.0], [0, 9], [0, 1, 0], [0, 2], [0, 1, 4],
                     [0, 1, 2, 3], [0, 1, 2, 5], [0, 3, 6, 7, 8, 5]):
            with self.subTest(path=path), self.assertRaises(ValueError):
                trace_crossing(board, path)
        self.assertFalse(trace_crossing(board, [0, 1, 2]).finished)
        self.assertEqual(trace_crossing(board, [0, 1]).fire, 8)
        self.assertEqual(trace_crossing(board, [0, 3, 6]).fire, 3)
        with self.assertRaises(ValueError):
            trace_crossing({**board, "fire": 0}, [0, 1])
        with self.assertRaises(ValueError):
            trace_crossing({**board, "lamps": 1}, [0, 1, 2, 5, 8])

    def test_wind_ward_and_extra_flame_are_different_tradeoffs(self):
        board = {"rows": ["S~~+G"], "fire": 5, "wards": 1, "ember": 3, "lamps": 0}
        self.assertEqual(trace_crossing(board, [0, 1, 2]).fire, 2)
        self.assertEqual(trace_crossing({**board, "wards": 0}, [0, 1, 2]).fire, 1)
        self.assertEqual(trace_crossing(board, [0, 1, 2, 3]).fire, 4)
        self.assertTrue(trace_crossing({**board, "fire": 4}, [0, 1, 2, 3, 4]).finished)
        with self.assertRaisesRegex(ValueError, "灯火不够"):
            trace_crossing({**board, "fire": 4, "wards": 0, "ember": 4}, [0, 1, 2, 3, 4])

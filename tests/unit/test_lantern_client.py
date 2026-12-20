"""Check the browser's route simulation against actual server settlement."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from backend.services.lantern.crossing import CHARTS, crossing_board, trace_crossing
from tests.unit.test_lantern_crossing import solutions

ROOT = Path(__file__).parents[2]


@unittest.skipUnless(shutil.which("node"), "Node is required for the browser rules")
class ClientRouteTests(unittest.TestCase):
    def test_browser_hints_and_terrain_match_the_server_on_all_charts(self):
        cases = []
        for index in range(len(CHARTS)):
            for guide in ("paper", "spark"):
                for mirror in (False, True):
                    board = crossing_board(index, guide, mirror)
                    checks = [{"path": path, "fire": end.fire, "wards": end.wards, "letter": end.letter}
                              for path, end in solutions(board)]
                    cases.append({"board": board, "checks": checks})
        script = """
            import assert from 'node:assert/strict';
            import { readFileSync } from 'node:fs';
            import { nextHint, findRoute, readPath, startingPlace, neighbor } from './js/vue/lantern-path.js';
            const cases = JSON.parse(readFileSync(0, 'utf8'));
            const out = [];
            for (const {board, checks} of cases) {
                for (const {path, fire, wards, letter} of checks) {
                    assert.deepEqual(readPath(board, path),
                        {complete: true, lamps: board.lamps, fire, wards, letter});
                }
                const start = startingPlace(board);
                assert.ok(readPath(board, [start, start]).error);
                assert.equal(neighbor(board, board.rows[0].length, 'left'), -1);
                assert.equal(neighbor(board, board.rows[0].length - 1, 'right'), -1);
                const path = findRoute(board);
                const withMail = findRoute(board, [start], true);
                for (let step = 1; step < withMail.length; step++) {
                    const hint = nextHint(board, withMail.slice(0, step), true);
                    assert.deepEqual(hint, {back: 0, square: withMail[step]});
                }
                const withoutMail = checks.find(c => !c.letter).path;
                const back = nextHint(board, withoutMail, true);
                assert.ok(back.back > 0);
                assert.ok(findRoute(board, withoutMail.slice(0, -back.back), true));
                out.push([path, withMail]);
            }
            process.stdout.write(JSON.stringify(out));
        """
        result = subprocess.run([shutil.which("node"), "--input-type=module", "-e", script],
            input=json.dumps(cases), text=True, capture_output=True, timeout=40, cwd=ROOT)
        self.assertEqual(result.returncode, 0, result.stderr)
        for case, (path, with_mail) in zip(cases, json.loads(result.stdout), strict=True):
            self.assertTrue(trace_crossing(case["board"], path).finished)
            self.assertTrue(trace_crossing(case["board"], with_mail).letter)

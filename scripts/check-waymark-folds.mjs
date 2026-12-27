import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { routeDraft, survey, nudge } from '../js/vue/waymark-trace.js';

// Unit tests feed us the real server diagrams and the two legal paths per chart.
let checks = 0;
for (const { chart, expected } of JSON.parse(readFileSync(0, 'utf8'))) {
    for (const mode in expected) assert.deepEqual(routeDraft(chart, mode), expected[mode]);
    for (let i = 0; i < 3 ** chart.columns.length; i++) {
        const choices = chart.columns.map((_, j) => Math.floor(i / (3 ** j)) % 3);
        const answer = Object.keys(expected).find(k => String(expected[k]) === String(choices)) || '';
        const status = survey(chart, choices);
        assert.equal(status.mode, answer);
        let next = choices;
        for (const _ of chart.columns) {
            const after = nudge(chart, next);
            if (after !== next) assert.equal(after.filter((n, j) => n !== next[j]).length, 1);
            next = after;
        }
        assert.equal(survey(chart, next).mode, status.heading || 'wind');
        checks++;
    }
}
console.log(checks);

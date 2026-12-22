// Run the exact classic scripts shipped with the static site, without a server.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
globalThis.window = globalThis;
require("../docs/demo/replay-data.js");
require("../docs/demo/world.js");
require("../docs/demo/policy.js");
require("../docs/demo/simulation.js");

const extra = JSON.parse(fs.readFileSync(0, "utf8"));
const matches = [...Object.values(MATCHES), ...extra];
let frames = 0;
for (const expected of matches) {
  const { seed, scenario } = expected;
  const actual = simulateMatch(seed, scenario, expected.ids);
  const label = scenario + "/" + seed;
  assert.deepEqual(actual.grid, expected.grid, label + " map");
  assert.deepEqual(actual.items, expected.items, label + " resources");
  for (const [i, team] of expected.teams.entries()) {
    const result = actual.teams[i];
    const name = label + " team " + i;
    team.forEach((frame, tick) => {
      assert.deepEqual(result[tick], frame, name + " tick " + tick);
      if (tick + 1 < team.length) {
        frame.agents.forEach((agent, index) => {
          const decision = actual.decisions[i][tick][index];
          if (agent[4] === "ACTIVE") assert.ok(decision.action && decision.reason, name);
          else assert.equal(decision, null);
        });
      }
      frames++;
    });
    assert.equal(result.length, team.length, name + " duration");
  }
}
for (const seed of [-1, 2 ** 31, 0.5, NaN]) {
  assert.throws(() => simulateMatch(seed, "loop"), RangeError);
}
assert.throws(() => simulateMatch(0, "invalid"), RangeError);
console.log("Browser parity:", matches.length, "map/seed pairs,", frames, "frames");

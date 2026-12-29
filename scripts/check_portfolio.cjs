// Exercise the shipped PF-02 comparison with the replay verified by the Python CI.
"use strict";

const assert = require("node:assert/strict");
globalThis.window = globalThis;
require("../docs/demo/portfolio-replay.js");
require("../docs/demo/portfolio.js");

const record = PORTFOLIO_REPLAY;
const { match, firstDifference, compareObservation, clamp } = Portfolio;
const commandNames = ["UP", "RIGHT", "DOWN", "LEFT", "COLLECT", "WAIT", "EXTRACT"];

const ppo = match(record, "ppo");
const si = match(record, "si");
let commands = 0;
for (const replay of [ppo, si]) {
  assert.equal(replay.seed, 610200);
  assert.equal(replay.scenario, "fork");
  assert.deepEqual(replay.teams[0][0], replay.teams[1][0]);
  for (const [team, id] of replay.ids.entries()) {
    const { frames, turns } = record.policies.find((policy) => policy.id === id);
    assert.deepEqual(replay.teams[team], frames);
    assert.equal(replay.decisions[team].length, frames.length - 1);
    assert.equal(replay.decisions[team][frames.length - 1], undefined);
    for (const [tick, turn] of turns.entries()) {
      assert.equal(turn.tick, tick + 1);
      for (const [index, original] of turn.agents.entries()) {
        const decision = replay.decisions[team][tick][index];
        assert.equal(original !== null, frames[tick].agents[index][4] === "ACTIVE");
        const expected = original === null
          ? null
          : {
              action: commandNames[original.submitted],
              applied: commandNames[original.applied],
              outcome: original.outcome,
              observation: original.observation,
              collision: original.outcome === "COLLISION_LOST",
            };
        assert.deepEqual(decision, expected);
        if (decision) commands++;
      }
    }
  }
}
assert.equal(commands, 1314); // Includes basic FM in each comparison.

assert.deepEqual(firstDifference(ppo), { tick: 0, index: 0 });
for (let i = 0; i < record.agentIds.length; i++) {
  assert.deepEqual(firstDifference(ppo, i), { tick: 0, index: i });
}
assert.deepEqual(firstDifference(si), { tick: 85, index: 1 });
assert.deepEqual(firstDifference(si, 0), { tick: 94, index: 0 });
assert.deepEqual(firstDifference(si, 1), { tick: 85, index: 1 });
assert.equal(firstDifference(si, 2), null);

assert.equal(compareObservation(ppo, 0, 0), "same");
assert.equal(compareObservation(ppo, 1, 0), "different");
assert.equal(compareObservation(si, 85, 1), "same");
assert.equal(compareObservation(si, 94, 0), "different");
assert.equal(compareObservation(si, 109, 0), "inactive");
assert.equal(compareObservation(si, 180, 0), "inactive");
assert.equal(compareObservation(si, 85, 2), "inactive");

const wait = ppo.decisions[1][0][1];
assert.equal(wait.action, "WAIT");
assert.equal(wait.applied, "WAIT");
assert.equal(wait.collision, false);
const collision = si.decisions[1][97][1];
assert.equal(collision.action, "DOWN");
assert.equal(collision.applied, "WAIT");
assert.equal(collision.collision, true);

const swapped = { ...record, policies: [...record.policies].reverse() };
assert.deepEqual(match(swapped, "ppo"), ppo);
assert.throws(() => match(record, "hybrid"), RangeError);
assert.throws(() => match({ ...record, schemaVersion: 0 }, "si"), RangeError);
assert.throws(() => match({ ...record, policies: [] }, "si"), RangeError);

// A command comparison ignores applied-action differences and the stopped team.
const command = { action: "UP", applied: "UP" };
const synthetic = {
  agentIds: ["one", "two"],
  decisions: [
    [[command, command], [command, command]],
    [[{ ...command, applied: "WAIT" }, null]],
  ],
};
assert.equal(firstDifference(synthetic), null);
assert.equal(firstDifference(synthetic, 1), null);

assert.equal(clamp(-1, 180), 0);
assert.equal(clamp(89.9, 180), 89);
assert.equal(clamp(180, 180), 180);
assert.equal(clamp(180, 109), 109);
assert.equal(clamp(NaN, 180), 0);
console.log("Portfolio comparison:", commands, "commands across FM/PPO and FM/F-11");

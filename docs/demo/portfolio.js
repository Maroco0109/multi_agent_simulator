"use strict";

window.Portfolio = (() => {
  const movement = { N: "UP", E: "RIGHT", S: "DOWN", W: "LEFT" };

  function match(record, opponent) {
    if (opponent !== "si" && opponent !== "ppo") {
      throw new RangeError("Unknown portfolio opponent");
    }
    if (record.schemaVersion !== 1) throw new RangeError("Unsupported portfolio replay version");
    const ids = ["fm", opponent];
    const policies = ids.map((id) => {
      const policy = record.policies.find((entry) => entry.id === id);
      if (!policy) throw new RangeError("Missing portfolio policy " + id);
      return policy;
    });
    const actionNames = record.actions.map(({ type, direction }) =>
      type === "MOVE" ? movement[direction] : type,
    );
    return {
      seed: record.seed,
      scenario: record.scenario,
      grid: record.grid,
      items: record.items,
      agentIds: record.agentIds,
      rules: record.rules,
      ids,
      policies,
      teams: policies.map(({ frames }) => frames),
      decisions: policies.map(({ turns }) =>
        turns.map(({ agents }) =>
          agents.map((entry) =>
            entry === null
              ? null
              : {
                  action: actionNames[entry.submitted],
                  applied: actionNames[entry.applied],
                  outcome: entry.outcome,
                  observation: entry.observation,
                  collision: entry.outcome === "COLLISION_LOST",
                },
          ),
        ),
      ),
    };
  }

  function firstDifference(replay, index = null) {
    const [left, right] = replay.decisions;
    const indices = index === null ? replay.agentIds.map((_, i) => i) : [index];
    for (let tick = 0; tick < Math.min(left.length, right.length); tick++) {
      for (const i of indices) {
        const a = left[tick][i];
        const b = right[tick][i];
        if (a && b && a.action !== b.action) return { tick, index: i };
      }
    }
    return null;
  }

  function compareObservation(replay, tick, index) {
    const left = replay.decisions[0][tick]?.[index];
    const right = replay.decisions[1][tick]?.[index];
    if (!left || !right) return "inactive";

    const a = replay.teams[0][tick].agents[index];
    const b = replay.teams[1][tick].agents[index];
    if (a.some((value, i) => value !== b[i])) return "different";

    // Recorded observations use canonical ordering for visible cells and legal actions.
    const fields = ["tiles", "resources", "peers", "legalActions"];
    const sameView = fields.every(
      (field) =>
        JSON.stringify(left.observation[field]) === JSON.stringify(right.observation[field]),
    );
    return sameView ? "same" : "different";
  }

  function clamp(tick, end) {
    return Number.isFinite(tick) ? Math.max(0, Math.min(Math.trunc(tick), end)) : 0;
  }

  return { match, firstDifference, compareObservation, clamp };
})();

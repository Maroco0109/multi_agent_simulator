// Fixed 20x20 resource race. Decisions read the same pre-tick state, including occupied cells.
(() => {
  "use strict";
  const moves = { UP: [0, -1], RIGHT: [1, 0], DOWN: [0, 1], LEFT: [-1, 0] };
  const active = (agent) => agent[4] === "ACTIVE";

  function advance(world, frame, policies, collisionSeed, tick) {
    const decisions = frame.agents.map((agent, i) =>
      active(agent) ? policies[i](world, frame, i, tick) : null,
    );
    const actions = decisions.map((d) => d?.action);
    const winners = new Map();
    const rank = (i) => deriveSeed(collisionSeed, tick + 1, "agent_0" + (i + 1));
    actions.forEach((action, i) => {
      if (!moves[action]) return;
      const [x, y] = frame.agents[i];
      const [dx, dy] = moves[action];
      const target = (y + dy) * 20 + x + dx;
      const other = winners.get(target);
      if (other === undefined) winners.set(target, i);
      else if (rank(i) < rank(other)) {
        actions[other] = "WAIT";
        winners.set(target, i);
      } else actions[i] = "WAIT";
    });

    const remaining = frame.remaining.slice();
    let score = frame.score;
    const agents = frame.agents.map((agent, i) => {
      if (!active(agent)) return agent;
      let [x, y, energy, loot] = agent;
      const action = actions[i];
      if (action === "EXTRACT") {
        score += 20 + 10 * loot;
        return [x, y, energy, loot, "EXTRACTED"];
      }
      if (action === "COLLECT") {
        const slot = remaining.findIndex((id) => world.items[id][0] === x && world.items[id][1] === y);
        if (slot < 0) throw new Error("No resource on this cell");
        const [id] = remaining.splice(slot, 1);
        if (world.items[id][2] === "SUPPLY") energy = Math.min(100, energy + 20);
        else loot++;
      } else if (moves[action]) {
        x += moves[action][0];
        y += moves[action][1];
      } else if (action !== "WAIT") throw new Error("Invalid FM action");
      energy--;
      const status = energy === 0 ? "EXHAUSTED" : tick + 1 === 200 ? "TIMED_OUT" : "ACTIVE";
      return [x, y, energy, loot, status];
    });
    decisions.forEach((decision, i) => {
      if (decision && decision.action !== actions[i]) decision.collision = true;
    });
    return { frame: { score, agents, remaining }, decisions };
  }

  globalThis.simulateMatch = (seed, scenario, ids = ["fm", "failure"]) => {
    if (!Number.isInteger(seed) || seed < 0 || seed > 2147483647 || !["loop", "fork"].includes(scenario))
      throw new RangeError("Invalid seed or map");
    const world = { seed, ...makeWorld(seed, MAPS[scenario]) };
    const collisionSeed = deriveSeed(seed, "collision");
    const decisions = [];
    const teams = ids.map((id) => {
      const trace = [];
      decisions.push(trace);
      const policies = world.starts.map(() =>
        id === "ppo" || id === "hybrid" ? makePPO(id === "hybrid") : makePolicy(id),
      );
      const frames = [
        {
          score: 0,
          agents: world.starts.map(([x, y]) => [x, y, 100, 0, "ACTIVE"]),
          remaining: world.items.map((_, i) => i),
        },
      ];
      while (frames.at(-1).agents.some(active)) {
        const step = advance(world, frames.at(-1), policies, collisionSeed, frames.length - 1);
        frames.push(step.frame);
        trace.push(step.decisions);
      }
      return frames;
    });
    return { seed, scenario, grid: world.grid, items: world.items, teams, ids, decisions };
  };
})();

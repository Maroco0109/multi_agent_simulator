// Optional local visits PPO actor. Argmax is intentionally distinct from sampled RL-11 evaluation.
(() => {
  const dirs = [
      [0, -1],
      [1, 0],
      [0, 1],
      [-1, 0],
    ],
    names = ["UP", "RIGHT", "DOWN", "LEFT", "COLLECT", "WAIT", "EXTRACT"];
  const key = (x, y) => y * 20 + x;
  globalThis.makePPO = (hybrid = false) => {
    if (!globalThis.PPO_WEIGHTS) throw Error("Local PPO weights unavailable");
    const w = PPO_WEIGHTS.weights,
      visited = new Set(),
      floor = new Set(),
      exits = new Set();
    let goal, reason;
    const policy = (world, frame, index, tick) => {
      const [x, y, energy, loot] = frame.agents[index],
        here = key(x, y),
        features = Array(294).fill(0);
      const visible = new Set();
      const mark = (xx, yy, c) => (features[c * 49 + (yy - y + 3) * 7 + xx - x + 3] = 1);
      for (let yy = Math.max(0, y - 3); yy <= Math.min(19, y + 3); yy++)
        for (let xx = Math.max(0, x - 3); xx <= Math.min(19, x + 3); xx++) {
          if (Math.abs(xx - x) + Math.abs(yy - y) > 3) continue;
          visible.add(key(xx, yy));
          mark(xx, yy, 0);
          if (world.grid[yy][xx] === "#") mark(xx, yy, 1);
          else floor.add(key(xx, yy));
          if (world.grid[yy][xx] === "E") {
            mark(xx, yy, 2);
            goal = [xx, yy];
            exits.add(key(xx, yy));
          }
        }
      for (const id of frame.remaining) {
        const [xx, yy, kind] = world.items[id];
        if (visible.has(key(xx, yy))) mark(xx, yy, kind === "LOOT" ? 3 : 4);
      }
      const occupied = new Set();
      frame.agents.forEach((a, i) => {
        if (i !== index && a[4] === "ACTIVE" && visible.has(key(a[0], a[1]))) {
          occupied.add(key(a[0], a[1]));
          mark(a[0], a[1], 5);
        }
      });
      features.push(
        energy / 100,
        loot / 12,
        (200 - tick) / 200,
        goal ? 1 : 0,
        goal ? (goal[0] - x) / 19 : 0,
        goal ? (goal[1] - y) / 19 : 0,
      );
      for (let yy = y - 3; yy <= y + 3; yy++)
        for (let xx = x - 3; xx <= x + 3; xx++) features.push(visited.has(xx + "," + yy) ? 1 : 0);
      visited.add(x + "," + y);
      const legal = dirs.map(
        ([dx, dy]) =>
          x + dx >= 0 &&
          x + dx < 20 &&
          y + dy >= 0 &&
          y + dy < 20 &&
          world.grid[y + dy][x + dx] !== "#" &&
          !occupied.has(key(x + dx, y + dy)),
      );
      const item = frame.remaining.find((i) => world.items[i][0] === x && world.items[i][1] === y);
      legal.push(
        item !== undefined && (world.items[item][2] === "LOOT" || energy < 100),
        true,
        world.grid[y][x] === "E",
      );
      const layer = (input, weight, bias) =>
        weight.map((row, i) => row.reduce((sum, v, j) => sum + v * input[j], bias[i]));
      const hidden = layer(features, w["0.weight"], w["0.bias"]).map(Math.tanh);
      const logits = layer(hidden, w["2.weight"], w["2.bias"]).slice(0, 7);
      let chosen = 0;
      for (let i = 0; i < 7; i++)
        if (legal[i] && (!legal[chosen] || logits[i] > logits[chosen])) chosen = i;
      const prob =
        1 / legal.reduce((sum, valid, i) => sum + (valid ? Math.exp(logits[i] - logits[chosen]) : 0), 0);
      let action = chosen,
        trigger;
      if (hybrid && exits.size) {
        const queue = [here],
          distance = new Map([[here, 0]]),
          parent = new Map();
        for (let i = 0; i < queue.length; i++) {
          const p = queue[i],
            xx = p % 20,
            yy = Math.floor(p / 20);
          for (const [dx, dy] of dirs) {
            const nx = xx + dx,
              ny = yy + dy,
              q = key(nx, ny);
            if (
              nx >= 0 &&
              nx < 20 &&
              ny >= 0 &&
              ny < 20 &&
              floor.has(q) &&
              !occupied.has(q) &&
              !distance.has(q)
            ) {
              distance.set(q, distance.get(p) + 1);
              parent.set(q, p);
              queue.push(q);
            }
          }
        }
        let target = [...exits]
          .filter((p) => distance.has(p))
          .sort((a, b) => distance.get(a) - distance.get(b) || a - b)[0];
        if (target !== undefined) {
          const needed = distance.get(target) + 1;
          if (!reason) {
            if (loot >= 3) reason = "전리품 3개 확보";
            else if (energy <= needed + 5) reason = "귀환 에너지 확보";
            else if (200 - tick <= needed + 5) reason = "종료 시간 임박";
          }
          if (reason) {
            trigger = reason;
            if (target === here) action = 6;
            else {
              while (parent.get(target) !== here) target = parent.get(target);
              action = dirs.findIndex(([dx, dy]) => key(x + dx, y + dy) === target);
            }
          }
        }
      }
      policy.last = { features, logits, legal, proposal: chosen, probability: prob };
      return {
        action: names[action],
        reason:
          "PPO 최대 확률 " +
          (prob * 100).toFixed(1) +
          "% · " +
          names[chosen] +
          (trigger ? " · " + trigger : ""),
        override: action !== chosen,
      };
    };
    return policy;
  };
})();

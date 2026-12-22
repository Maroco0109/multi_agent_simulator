"use strict";
(() => {
  const dirs = [
    [0, -1, "UP"],
    [1, 0, "RIGHT"],
    [0, 1, "DOWN"],
    [-1, 0, "LEFT"],
  ];
  const key = (x, y) => y * 20 + x;
  const xy = (p) => [p % 20, Math.floor(p / 20)];
  const dist = (p, q) =>
    Math.abs((p % 20) - (q % 20)) + Math.abs(Math.floor(p / 20) - Math.floor(q / 20));
  const compare = (a, b) => {
    for (let i = 0; i < a.length; i++) {
      if (a[i] !== b[i]) return a[i] - b[i];
    }
    return 0;
  };
  // Each agent keeps a private map. Immediate targets use only the current vision.
  globalThis.makePolicy = (adjusted) => {
    const seen = new Set(),
      floor = new Set(),
      exits = new Set();
    let rng;
    return (world, frame, index, tick) => {
      const [x, y, energy, inventory] = frame.agents[index],
        here = key(x, y);
      const bounds = (x, y) => x >= 0 && y >= 0 && x < 20 && y < 20;
      const neighbors = (p) => {
        const [x, y] = xy(p);
        return dirs.filter(([dx, dy]) => bounds(x + dx, y + dy)).map(([dx, dy]) => key(x + dx, y + dy));
      };
      const visible = new Set();
      for (let yy = 0; yy < 20; yy++)
        for (let xx = 0; xx < 20; xx++)
          if (Math.abs(xx - x) + Math.abs(yy - y) <= 3) {
            const p = key(xx, yy);
            visible.add(p);
            seen.add(p);
            if (world.grid[yy][xx] !== "#") floor.add(p);
            else floor.delete(p);
            if (world.grid[yy][xx] === "E") exits.add(p);
          }
      const occupied = new Set(
        frame.agents.flatMap((a, i) =>
          i !== index && a[4] === "ACTIVE" && visible.has(key(a[0], a[1])) ? [key(a[0], a[1])] : [],
        ),
      );
      const known = new Set([...visible].filter((p) => floor.has(p) && !occupied.has(p)));
      const distance = new Map([[here, 0]]),
        parent = new Map(),
        queue = [here];
      for (let i = 0; i < queue.length; i++)
        for (const q of neighbors(queue[i]))
          if (known.has(q) && !distance.has(q)) {
            distance.set(q, distance.get(queue[i]) + 1);
            parent.set(q, queue[i]);
            queue.push(q);
          }
      const nearest = (items) =>
        items
          .filter((p) => distance.has(p))
          .sort((a, b) => distance.get(a) - distance.get(b) || a - b)[0];
      const targets = (kind) =>
        frame.remaining
          .filter((i) => world.items[i][2] === kind)
          .map((i) => key(...world.items[i]))
          .filter((p) => visible.has(p));
      let target,
        exit = false;
      if (energy < 100 && energy <= (adjusted ? 50 : 30)) target = nearest(targets("SUPPLY"));
      if (target === undefined && (inventory >= (adjusted ? 4 : 3) || energy <= (adjusted ? 30 : 20))) {
        const visibleExits = [...exits].filter((p) => visible.has(p));
        target = nearest(visibleExits);
        exit = target !== undefined;
        if (!visibleExits.length && exits.size) {
          const proximity = (p) => Math.min(...[...exits].map((e) => dist(p, e)));
          const waypoint = [...distance.keys()].sort(
            (a, b) => proximity(a) - proximity(b) || distance.get(a) - distance.get(b) || a - b,
          )[0];
          if (proximity(waypoint) < proximity(here)) target = waypoint;
        }
      }
      if (target === undefined) {
        target = nearest(targets("LOOT"));
        exit = false;
      }
      const move = (p) => {
        const [xx, yy] = xy(p);
        return dirs.find(([dx, dy]) => x + dx === xx && y + dy === yy)[2];
      };
      if (target !== undefined) {
        if (target === here) return exit ? "EXTRACT" : "COLLECT";
        while (parent.get(target) !== here) target = parent.get(target);
        return move(target);
      }
      // Frontier search uses remembered floor cells, with Python BFS tie ordering.
      const visited = new Set([...occupied, here]),
        frontier = [[here, 0, here]];
      const gain = adjusted ? 4 : 0,
        cost = adjusted ? 2 : 0;
      let best;
      for (let i = 0; i < frontier.length; i++) {
        const [p, d, first] = frontier[i];
        if (best && d - 3 * gain > best[0]) break;
        let unknown = 0;
        for (const q of neighbors(p)) {
          if (visited.has(q)) continue;
          if (floor.has(q)) {
            visited.add(q);
            frontier.push([q, d + 1, p === here ? q : first]);
          } else if (!seen.has(q)) unknown++;
        }
        if (unknown && d) {
          const rivals = [...occupied].filter((a) => dist(a, p) <= d).length;
          const [xx, yy] = xy(p),
            candidate = [d - gain * unknown + cost * rivals, d, yy, xx, first];
          if (!best || compare(candidate, best) < 0) best = candidate;
        }
      }
      if (best) return move(best[4]);
      const moves = dirs.filter(
        ([dx, dy]) =>
          bounds(x + dx, y + dy) &&
          world.grid[y + dy][x + dx] !== "#" &&
          !occupied.has(key(x + dx, y + dy)),
      );
      if (!moves.length) return "WAIT";
      if (!rng)
        rng = globalThis.makeRng(globalThis.deriveSeed(world.seed, "policy", "agent_0" + (index + 1)));
      return moves[rng.randbelow(moves.length)][2];
    };
  };
})();

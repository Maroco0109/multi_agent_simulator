/* Deterministic world generation, matching core/rng.py and resource_race.py. */
(() => {
  const mask = (1n << 64n) - 1n;
  const iv = [
    0x6a09e667f3bcc908n,
    0xbb67ae8584caa73bn,
    0x3c6ef372fe94f82bn,
    0xa54ff53a5f1d36f1n,
    0x510e527fade682d1n,
    0x9b05688c2b3e6c1fn,
    0x1f83d9abfb41bd6bn,
    0x5be0cd19137e2179n,
  ];
  const sigma = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
    [11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4],
    [7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8],
    [9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13],
    [2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9],
    [12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11],
    [13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10],
    [6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5],
    [10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0],
  ];
  const rotate = (v, n) => ((v >> n) | (v << (64n - n))) & mask;
  const bytes = (value, length) =>
    Array.from({ length }, (_, i) => Number((value >> BigInt((length - i - 1) * 8)) & 255n));
  const utf8 = (s) => Array.from(new TextEncoder().encode(s));
  function encode(value) {
    const isText = typeof value === "string";
    const n = isText ? 0n : BigInt(value);
    const payload = isText
      ? utf8(value)
      : bytes(n, Math.floor((n === 0n ? 0 : n.toString(2).length) / 8) + 1);
    return [isText ? 115 : 105, ...bytes(BigInt(payload.length), 4), ...payload];
  }
  // The simulator hashes short seed labels, never arbitrary messages.
  function hash(data) {
    if (data.length > 128) throw Error("Seed label too long");
    const h = [...iv];
    h[0] ^= 0x01010008n;
    const v = [...h, ...iv];
    v[12] ^= BigInt(data.length);
    v[14] ^= mask;
    const m = Array.from({ length: 16 }, (_, i) => {
      let value = 0n;
      for (let j = 0; j < 8; j++) value |= BigInt(data[8 * i + j] || 0) << BigInt(8 * j);
      return value;
    });
    const g = (a, b, c, d, x, y) => {
      v[a] = (v[a] + v[b] + x) & mask;
      v[d] = rotate(v[d] ^ v[a], 32n);
      v[c] = (v[c] + v[d]) & mask;
      v[b] = rotate(v[b] ^ v[c], 24n);
      v[a] = (v[a] + v[b] + y) & mask;
      v[d] = rotate(v[d] ^ v[a], 16n);
      v[c] = (v[c] + v[d]) & mask;
      v[b] = rotate(v[b] ^ v[c], 63n);
    };
    for (let r = 0; r < 12; r++) {
      const s = sigma[r % 10];
      g(0, 4, 8, 12, m[s[0]], m[s[1]]);
      g(1, 5, 9, 13, m[s[2]], m[s[3]]);
      g(2, 6, 10, 14, m[s[4]], m[s[5]]);
      g(3, 7, 11, 15, m[s[6]], m[s[7]]);
      g(0, 5, 10, 15, m[s[8]], m[s[9]]);
      g(1, 6, 11, 12, m[s[10]], m[s[11]]);
      g(2, 7, 8, 13, m[s[12]], m[s[13]]);
      g(3, 4, 9, 14, m[s[14]], m[s[15]]);
    }
    return bytes(h[0] ^ v[0] ^ v[8], 8)
      .reverse()
      .reduce((n, b) => (n << 8n) | BigInt(b), 0n);
  }
  function deriveSeed(root, ...labels) {
    return hash([...utf8("mas-sandbox/seed/v1"), ...encode(root), ...labels.flatMap(encode)]) >> 1n;
  }
  function makeRng(seed) {
    let counter = 0n;
    return {
      randbelow(size) {
        if (!Number.isSafeInteger(size) || size < 1) throw new RangeError("Invalid sample size");
        const n = BigInt(size),
          limit = (1n << 64n) - ((1n << 64n) % n);
        let value;
        do {
          value = hash([...utf8("mas-sandbox/rng/v1"), ...encode(seed), ...bytes(counter++, 8)]);
        } while (value >= limit);
        return Number(value % n);
      },
    };
  }
  function shuffle(items, seed) {
    const result = [...items],
      rng = makeRng(seed);
    for (let i = result.length - 1; i > 0; i--) {
      const j = rng.randbelow(i + 1);
      [result[i], result[j]] = [result[j], result[i]];
    }
    return result;
  }
  function makeWorld(seed, rows) {
    const exits = [],
      starts = [],
      candidates = [],
      grid = rows.map((row) => [...row].map((c) => (c === "#" ? "#" : ".")));
    rows.forEach((row, y) =>
      [...row].forEach((c, x) => {
        if (c === "E") exits.push([x, y]);
        if (/[1-9]/.test(c)) starts[Number(c) - 1] = [x, y];
      }),
    );
    const seen = new Set(),
      queue = [starts[0]];
    for (let i = 0; i < queue.length; i++) {
      const [x, y] = queue[i],
        key = x + "," + y;
      if (seen.has(key) || !grid[y] || grid[y][x] !== ".") continue;
      seen.add(key);
      if (rows[y][x] === ".") candidates.push([x, y]);
      queue.push([x + 1, y], [x - 1, y], [x, y + 1], [x, y - 1]);
    }
    candidates.sort((a, b) => a[1] - b[1] || a[0] - b[0]);
    const [x, y] = shuffle(exits, deriveSeed(seed, "world", "exit"))[0];
    grid[y][x] = "E";
    const items = shuffle(candidates, deriveSeed(seed, "world", "resources"))
      .slice(0, 20)
      .map((p, i) => [...p, i < 8 ? "SUPPLY" : "LOOT"]);
    items.sort((a, b) => a[1] - b[1] || a[0] - b[0]);
    return { grid: grid.map((row) => row.join("")), items, starts: starts.slice(0, 3) };
  }
  globalThis.makeRng = makeRng;
  globalThis.deriveSeed = deriveSeed;
  globalThis.makeWorld = makeWorld;
})();

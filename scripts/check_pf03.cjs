"use strict";

const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const demo = path.join(__dirname, "../docs/demo");
const read = (file) => readFileSync(path.join(demo, file), "utf8");

// Exercise the deployed scripts and the small subset of DOM they use.
function element() {
  return {
    attributes: {},
    children: [],
    textContent: "",
    setAttribute(name, value) { this.attributes[name] = String(value); },
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    focus() {},
  };
}

function open(file, hash = "") {
  const html = read(file);
  const ids = Object.fromEntries([...html.matchAll(/\bid="([^"]+)"/g)]
    .map(([, id]) => [id, element()]));
  for (const [, id, options] of html.matchAll(/<select id="([^"]+)"[^>]*>([\s\S]*?)<\/select>/g)) {
    ids[id].options = [...options.matchAll(/<option([^>]*)>([^<]+)/g)]
      .map(([, attrs, text]) => ({
        value: attrs.match(/value="([^"]+)"/)?.[1] ?? text,
        selected: attrs.includes("selected"),
        text,
      }));
    ids[id].value = (ids[id].options.find((option) => option.selected) ?? ids[id].options[0]).value;
  }

  const output = element();
  const boards = element();
  const events = element();
  const template = {
    content: { firstElementChild: { cloneNode() {
      const canvas = { ...element(), width: 600, getContext: () => new Proxy({}, {
        get: () => () => {},
      }) };
      const nodes = { h3: element(), canvas, ".state": element(), ".remaining": element(),
        ".messages": element() };
      return { querySelector: (selector) => nodes[selector] };
    } } },
  };
  const document = {
    createElement: element,
    getElementById: (id) => ids[id],
    querySelector: (selector) => selector.startsWith("#") ? ids[selector.slice(1)] :
      ({ output, ".boards": boards, ".events": events, template })[selector],
  };
  if (ids.tick) {
    // The range input exposes strings and clamps to its bounds in the browser.
    let tick = 69;
    let max = 100;
    Object.defineProperties(ids.tick, {
      max: { get: () => String(max), set: (value) => { max = Number(value); } },
      value: {
        get: () => String(tick),
        set: (value) => { tick = Math.min(max, Math.max(1, Number(value))); },
      },
    });
  }
  const listeners = {};
  const timers = new Map();
  let nextTimer = 0;
  const sandbox = vm.createContext({
    document,
    location: { hash },
    addEventListener(type, handler) { listeners[type] = handler; },
    setInterval(handler) { timers.set(++nextTimer, handler); return nextTimer; },
    clearInterval(timer) { timers.delete(timer); },
  });
  sandbox.window = sandbox;
  for (const [, source] of html.matchAll(/<script[^>]+src="([^"]+)"/g)) {
    vm.runInContext(read(source), sandbox, { filename: source });
  }
  return { ids, output, boards, events, timers, changeHash(next) {
    sandbox.location.hash = next;
    listeners.hashchange();
  } };
}

function checkRound({ ids }, arm, seed, step, status, version) {
  assert.equal(ids.arm.value, arm);
  assert.equal(ids.seed.value, seed);
  assert.equal(ids.steps.children.findIndex((button) => button.attributes["aria-pressed"] === "true") + 1, step);
  assert.equal(ids.status.textContent, status + " · 기록 " + version);
  assert.ok(ids.note.textContent.startsWith("활성 " + version));
}

function checkTick({ ids, output, boards, timers }, groups, tick) {
  assert.equal(ids.tick.value, String(tick));
  assert.equal(output.textContent, tick + " / " + ids.tick.max + "틱");
  assert.deepEqual(boards.children.map((card) => card.querySelector("h3").textContent[0]), groups);
  assert.equal(ids.play.textContent, "재생");
  assert.equal(timers.size, 0);
}

const strategy = open("si07.html");
checkRound(strategy, "F", "11", 4, "기각", "v1");
strategy.ids.steps.children[8].onclick();
checkRound(strategy, "F", "11", 9, "채택", "v3");
strategy.ids.rollback.onclick();
assert.equal(strategy.ids.note.textContent, "미리보기 v2　[35, 3, 25, 0, 0]");
strategy.ids.rollback.onclick();
assert.equal(strategy.ids.note.textContent, "활성 v3　[35, 3, 30, 0, 0]");
strategy.ids.arm.value = "E";
strategy.ids.arm.onchange();
strategy.ids.seed.value = "33";
strategy.ids.seed.onchange();
assert.equal(strategy.ids.steps.children.length, 10);
assert.match(strategy.ids.change.textContent, /^9회차/);

const transport = open("co08.html");
checkTick(transport, ["A", "B"], 69);
transport.ids.dropout.onclick();
checkTick(transport, ["D", "E"], 40);
assert.match(transport.boards.children[1].querySelector(".state").textContent, /A 이탈/);
transport.events.children.find((button) => button.textContent.startsWith("43 ")).onclick();
checkTick(transport, ["D", "E"], 43);
assert.match(transport.boards.children[1].querySelector(".messages").textContent, /C ASSIGN → B/);
transport.ids.play.onclick();
assert.equal(transport.ids.play.textContent, "정지");
for (const next of transport.timers.values()) next();
assert.equal(transport.ids.tick.value, "44");
transport.ids.prev.onclick();
checkTick(transport, ["D", "E"], 43);
transport.ids.next.onclick();
checkTick(transport, ["D", "E"], 44);
transport.events.children.find((button) => button.textContent.startsWith("73 ")).onclick();
assert.match(transport.boards.children[0].querySelector(".state").textContent, /배송 완료/);
transport.events.children.find((button) => button.textContent.startsWith("86 ")).onclick();
checkTick(transport, ["D", "E"], 86);
transport.events.children.at(-1).onclick();
assert.match(transport.boards.children[1].querySelector(".state").textContent, /인원 부족/);

// History traversal can restore form controls after the page has rendered its first scene.
for (const [page, ids] of [
  ["index.html", ["time", "agent", "view", "speed"]],
  ["si07.html", ["arm", "seed", "terrain"]],
  ["co08.html", ["tick"]],
]) {
  const html = read(page);
  for (const id of ids) {
    const control = html.match(new RegExp(`<(?:input|select)[^>]*\\bid="${id}"[^>]*>`))?.[0];
    assert.match(control, /\bautocomplete="off"/, page + " #" + id);
  }
}

const index = read("index.html");
const scenes = new Set([...index.matchAll(/href="((?:si07|co08)\.html#[^"]+)"/g)]
  .map(([, href]) => href));
assert.deepEqual(scenes, new Set([
  "si07.html#f11-1", "si07.html#f11-4", "co08.html#normal-71", "co08.html#dropout-43",
]));

for (const href of scenes) {
  const [page, fragment] = href.split("#");
  const lab = open(page, "#" + fragment);
  if (page === "si07.html") {
    const first = fragment === "f11-1";
    checkRound(lab, "F", "11", first ? 1 : 4, first ? "채택" : "기각", "v1");
    assert.equal(lab.ids.change.textContent, first ? "1회차　보급 기준 30 → 35" : "4회차　탐색 가중치 0 → 1");
    assert.deepEqual(lab.ids.numbers.children.slice(0, 2).map((box) => box.children[1].textContent),
      first ? ["+300", "+5"] : ["+180", "0"]);
    assert.equal(lab.ids.note.textContent, "활성 v1　[35, 3, 20, 0, 0]");
    if (first) assert.match(lab.ids.genes.innerHTML, /<td>30<\/td><td>35<\/td><td>35<\/td>/);
    else assert.match(lab.ids.genes.innerHTML, /<td>0<\/td><td>1<\/td><td>0<\/td>/);
  } else {
    const normal = fragment === "normal-71";
    checkTick(lab, normal ? ["A", "B"] : ["D", "E"], normal ? 71 : 43);
  }
}

strategy.ids.rollback.onclick();
strategy.ids.loss.onclick();
assert.match(strategy.ids.note.textContent, /^미리보기/);
assert.equal(strategy.ids.replay.src, "si07-failure.mp4");
strategy.changeHash("#f11-1");
checkRound(strategy, "F", "11", 1, "채택", "v1");
assert.equal(strategy.ids.replay.src, "si07-success.mp4");
strategy.changeHash("#f11-4");
checkRound(strategy, "F", "11", 4, "기각", "v1");

transport.ids.play.onclick();
assert.equal(transport.timers.size, 1);
transport.changeHash("#normal-71");
checkTick(transport, ["A", "B"], 71);
transport.ids.play.onclick();
transport.changeHash("#dropout-43");
checkTick(transport, ["D", "E"], 43);
assert.match(transport.boards.children[1].querySelector(".messages").textContent, /C ASSIGN → B/);

for (const hash of ["", "#F11-1", "#f11-11", "#f11-1extra", "#f11-1%20"]) {
  checkRound(open("si07.html", hash), "F", "11", 4, "기각", "v1");
  strategy.changeHash("#f11-1");
  strategy.ids.rollback.onclick();
  strategy.changeHash(hash);
  checkRound(strategy, "F", "11", 4, "기각", "v1");
}
for (const hash of ["", "#NORMAL-71", "#normal-999", "#dropout-43more", "#normal-71%20"]) {
  checkTick(open("co08.html", hash), ["A", "B"], 69);
  transport.changeHash("#dropout-43");
  transport.ids.play.onclick();
  transport.changeHash(hash);
  checkTick(transport, ["A", "B"], 69);
}

console.log("PF-03: four live fragments, defaults, hash changes and lab controls verified");

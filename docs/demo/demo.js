"use strict";

const choices = document.querySelectorAll(".choices button");
choices.forEach((button, index) => {
  button.onclick = () => {
    choices.forEach((item) => item.setAttribute("aria-pressed", item === button));
    const values = index ? [39.6, 87.52] : [11.48, 46.28];
    document.querySelectorAll("#chart b").forEach((label, i) => {
      label.textContent = values[i].toFixed(2) + "%";
      document.querySelectorAll("#chart i")[i].style.width = label.textContent;
    });
  };
});

const colors = ["#83baff", "#ff96bc", "#c3a2ff"];
const center = (n) => 40 * n + 20;

function draw(ctx, match, frames, tick, focus, mode) {
  const frame = frames[tick];
  ctx.fillStyle = "#091421";
  ctx.fillRect(0, 0, 800, 800);
  match.grid.forEach((row, y) =>
    [...row].forEach((tile, x) => {
      ctx.fillStyle = tile === "#" ? "#354a63" : "#101f31";
      ctx.fillRect(x * 40 + 2, y * 40 + 2, 36, 36);
      if (tile === "E") {
        ctx.strokeStyle = "#66efc1";
        ctx.lineWidth = 6;
        ctx.strokeRect(x * 40 + 4, y * 40 + 4, 32, 32);
      }
    }),
  );
  for (const id of frame.remaining) {
    const [x, y, kind] = match.items[id];
    const observer = frame.agents[focus];
    if (
      mode !== "all" &&
      (observer[4] !== "ACTIVE" || Math.abs(x - observer[0]) + Math.abs(y - observer[1]) > 3)
    )
      continue;
    ctx.save();
    ctx.translate(center(x), center(y));
    if (kind === "LOOT") {
      ctx.fillStyle = "#ffcf70";
      ctx.rotate(Math.PI / 4);
      ctx.fillRect(-9, -9, 18, 18);
    } else {
      ctx.fillStyle = "#e2ecff";
      ctx.fillRect(-4, -13, 8, 26);
      ctx.fillRect(-13, -4, 26, 8);
    }
    ctx.restore();
  }
  frame.agents.forEach((agent, i) => {
    if (mode !== "all" && i !== focus) return;
    ctx.strokeStyle = colors[i] + "99";
    ctx.lineWidth = 8;
    ctx.lineJoin = "round";
    ctx.beginPath();
    for (let t = 0; t <= tick; t++) {
      const [x, y] = frames[t].agents[i];
      ctx.lineTo(center(x), center(y));
    }
    ctx.stroke();
  });
  if (mode !== "all") {
    // Shade the observer's history, without giving agents any extra information.
    const seen = new Set();
    for (let t = mode === "memory" ? 0 : tick; t <= tick; t++) {
      const [x, y, , , status] = frames[t].agents[focus];
      if (status !== "ACTIVE") continue;
      for (let dy = -3; dy <= 3; dy++)
        for (let dx = -3; dx <= 3; dx++) {
          if (Math.abs(dx) + Math.abs(dy) <= 3 && x + dx >= 0 && x + dx < 20)
            seen.add((y + dy) * 20 + x + dx);
        }
    }
    const [x, y, , , status] = frame.agents[focus];
    for (let row = 0; row < 20; row++)
      for (let col = 0; col < 20; col++) {
        const visible = status === "ACTIVE" && Math.abs(row - y) + Math.abs(col - x) <= 3;
        ctx.fillStyle = visible ? "#66efc125" : seen.has(row * 20 + col) ? "#06101e88" : "#050b15";
        ctx.fillRect(col * 40, row * 40, 40, 40);
      }
  }
  frame.agents.forEach(([x, y, , , status], i) => {
    if (mode !== "all" && i !== focus) {
      const a = frame.agents[focus];
      if (a[4] !== "ACTIVE" || Math.abs(a[0] - x) + Math.abs(a[1] - y) > 3) return;
    }
    if (i === focus && status === "ACTIVE") {
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.arc(center(x), center(y), 24, 0, 2 * Math.PI);
      ctx.stroke();
    }
    if (status === "EXTRACTED") return;
    ctx.fillStyle = colors[i];
    ctx.beginPath();
    ctx.arc(center(x), center(y), 20, 0, 2 * Math.PI);
    ctx.fill();
    ctx.fillStyle = "#091421";
    ctx.textAlign = "center";
    ctx.font = "bold 29px sans-serif";
    ctx.fillText(status === "ACTIVE" ? i + 1 : "×", center(x), center(y) + 10);
  });
}

function stats(frame) {
  const escaped = frame.agents.filter((a) => a[4] === "EXTRACTED").length;
  return (
    `<div class="points"><div class="score">${frame.score}<span> / 180</span></div>
    <span>${escaped}/3 탈출</span></div>` +
    frame.agents
      .map(([x, y, energy, loot, status], i) => {
        const label = status === "ACTIVE" ? "에너지 " + energy : outcomes[status];
        return `<div style="--agent:${colors[i]}"><div class="stat"><b>● ${i + 1}번</b><span>${label}</span></div>
      <div class="energy"><i style="width:${energy}%"></i></div>
      <div class="position">(${x}, ${y}) · 전리품 ${loot}개</div></div>`;
      })
      .join("")
  );
}

const outcomes = { EXTRACTED: "탈출", EXHAUSTED: "소진", TIMED_OUT: "시간 초과" };
const scenes = [
  [0, "두 팀 모두 탐색할 곳과 출구를 기억하는 FM 전략을 씁니다. 시작 위치와 자원은 같습니다."],
  [53, "B팀 3번이 전리품 4개를 들고 먼저 탈출했습니다. 분홍색 2번의 귀환 경로를 따라가 보세요."],
  [56, "B팀 2번도 전리품 4개를 들고 탈출해 60점을 더했습니다. A팀 2번은 여전히 탐색 중입니다."],
  [90, "A팀에서 처음으로 1번이 탈출해 70점을 얻었습니다."],
  [99, "B팀은 전원 탈출해 180점으로 경기를 마쳤습니다. A팀은 두 명이 남았습니다."],
  [120, "A팀 2번은 출구 세 칸 앞에서 에너지를 모두 써서 전리품 3개를 점수로 바꾸지 못했습니다."],
  [140, "A팀 3번도 에너지가 소진됐습니다. A팀은 1명 탈출로 70점, B팀은 3명 탈출로 180점을 얻었습니다."],
];

const policyInfo = {
  greedy: ["Greedy", "현재 시야 안에서 목표를 찾습니다."],
  planner: ["Planner", "기억한 지도에서 목표까지 경로를 계획합니다."],
  fm: ["기본 FM", "미탐색 경계를 찾고 출구를 기억합니다."],
  failure: ["실패 기반 FM", "실패 진단으로 귀환·탐색 기준을 조정했습니다."],
  evolution: ["진화 FM", "진화 탐색으로 전략 변수 5개를 최적화했습니다."],
  si: ["자기개선 FM", "LLM이 제안해 검증을 통과한 전략을 씁니다."],
  ppo: ["방문 기억 PPO", "방문 이력으로 다음 행동을 추론합니다."],
  hybrid: ["PPO + 귀환", "PPO 제안에 귀환 규칙을 적용합니다."],
};
const presets = [
  ["기억과 탐색", "greedy", "fm"],
  ["계획과 탐색", "planner", "fm"],
  ["실패 기반 개선", "fm", "failure"],
  ["진화 탐색", "fm", "evolution"],
  ["자기개선", "fm", "si"],
  ["최적화 방식", "evolution", "si"],
  ["규칙과 강화학습", "fm", "ppo"],
  ["귀환 규칙 개입", "ppo", "hybrid"],
];
const verbs = {
  UP: "위로",
  RIGHT: "오른쪽",
  DOWN: "아래로",
  LEFT: "왼쪽",
  COLLECT: "수집",
  WAIT: "대기",
  EXTRACT: "탈출",
};
function validWeights(model) {
  const w = model?.weights;
  const vector = (v, n) =>
    Array.isArray(v) && v.length === n && v.every((x) => Number.isFinite(x) && Math.abs(x) < 1e6);
  const matrix = (v, n, m) => Array.isArray(v) && v.length === n && v.every((row) => vector(row, m));
  return (
    w &&
    model.memory === "visits" &&
    model.seed === 11 &&
    model.selection === "argmax" &&
    matrix(w["0.weight"], 64, 349) &&
    vector(w["0.bias"], 64) &&
    matrix(w["2.weight"], 8, 64) &&
    vector(w["2.bias"], 8)
  );
}

function replay() {
  const el = (id) => document.getElementById(id);
  const boards = document.querySelectorAll(".team");
  const markers = document.querySelector(".markers");
  const seed = el("seed");
  const scenario = el("scenario");
  const form = el("seed-form");
  let match, end, events, timer;

  const selects = [...document.querySelectorAll(".policy")];
  const preset = el("preset"),
    agent = el("agent"),
    view = el("view");
  const slider = el("time");
  let overrides = [];
  const ids = () => selects.map((select) => select.value);
  const isPpo = (id) => id === "ppo" || id === "hybrid";
  function options() {
    preset.replaceChildren(new Option("직접 조합", "custom"));
    preset.options[0].disabled = true;
    presets.forEach(([name, left, right], i) => {
      if (!isPpo(right) || window.PPO_WEIGHTS) preset.add(new Option(name, String(i)));
    });
    selects.forEach((select) => {
      select.replaceChildren();
      for (const [id, [name]] of Object.entries(policyInfo)) {
        if (!isPpo(id) || window.PPO_WEIGHTS) select.add(new Option(name, id));
      }
    });
  }
  function choose(left, right) {
    selects[0].value = left;
    selects[1].value = right;
    const index = presets.findIndex(([, a, b]) => a === left && b === right);
    preset.value = index < 0 ? "custom" : String(index);
  }
  function pause() {
    clearInterval(timer);
    timer = null;
    el("play").textContent = slider.valueAsNumber === end ? "▶ 다시 재생" : "▶ 재생";
  }

  function render(tick) {
    slider.value = tick;
    el("clock").textContent = String(tick).padStart(3, "0") + " / " + end + " 틱";
    el("prev").disabled = tick === 0;
    el("next").disabled = tick === end;
    markers
      .querySelectorAll("button")
      .forEach((button) => button.setAttribute("aria-pressed", Number(button.dataset.tick) === tick));
    match.teams.forEach((team, i) => {
      const t = Math.min(tick, team.length - 1);
      const focus = Number(agent.value);
      draw(boards[i].querySelector("canvas").getContext("2d"), match, team, t, focus, view.value);
      const d = match.decisions[i][t]?.[focus];
      const panel = boards[i].parentElement.querySelector(".decision");
      panel.classList.toggle("intervened", Boolean(d?.override));
      const label = focus + 1 + "번 · ";
      panel.textContent = d
        ? label +
          (t + 1) +
          "틱 " +
          (d.override ? "규칙 개입 · " : "") +
          verbs[d.action] +
          (d.collision ? " → 충돌로 대기" : "") +
          " · " +
          d.reason
        : label + outcomes[team[t].agents[focus][4]] + " · 행동 종료";
      boards[i].querySelector(".stats").innerHTML = stats(team[t]);
    });
    const recent = events.filter(([start]) => start <= tick).at(-1);
    el("story").textContent = recent
      ? recent[1]
      : "두 팀은 같은 위치와 자원으로 시작합니다. ±1틱으로 이동하거나 시간 막대에서 방향키를 누르세요.";
    if (tick === end || !timer) pause();
  }

  function play() {
    pause();
    if (slider.valueAsNumber === end) render(0);
    el("play").textContent = "Ⅱ 일시정지";
    timer = setInterval(() => render(slider.valueAsNumber + 1), 1000 / el("speed").value);
  }

  el("play").onclick = () => (timer ? pause() : play());
  el("reset").onclick = () => {
    pause();
    render(0);
  };
  el("speed").onchange = () => {
    if (timer) play();
  };
  slider.oninput = () => {
    pause();
    render(slider.valueAsNumber);
  };
  function jump(tick) {
    pause();
    render(tick);
  }
  el("prev").onclick = () => jump(slider.valueAsNumber - 1);
  el("next").onclick = () => jump(slider.valueAsNumber + 1);

  function show(data, tick = 0) {
    match = data;
    end = Math.max(...match.teams.map((team) => team.length)) - 1;
    slider.max = end;
    const map = match.scenario === "loop" ? "순환형" : "분기형";
    el("current").textContent =
      map +
      " · 시드 " +
      match.seed +
      (match === window.PPO_REPLAY ? " · PPO 평가 기록" : " · 브라우저 계산");
    const scores = match.teams.map((team) => team.at(-1).score);
    el("result").textContent =
      "시드 " + match.seed + " 최종 점수는 A팀 " + scores[0] + "점, B팀 " + scores[1] + "점입니다. ";
    const isArchive = match === window.PPO_REPLAY;
    const pair = isArchive ? ["ppo", "hybrid"] : match.ids;
    const example = match.seed === 9000 && match.scenario === "loop" && pair.join() === "fm,failure";
    document
      .querySelectorAll(".explain")
      .forEach((line, i) => (line.textContent = policyInfo[pair[i]][1]));
    const context = [];
    el("genes").hidden = !pair.some((id) => GENES[id]);
    el("parameters").textContent = pair
      .map((id, i) => {
        if (!GENES[id]) return "";
        const [low, carry, critical, gain, cost] = GENES[id];
        return (
          (i ? "B" : "A") +
          "팀 · " +
          policyInfo[id][0] +
          "　보급 " +
          low +
          " · 귀환 전리품 " +
          carry +
          " · 긴급 귀환 " +
          critical +
          " · 탐색 가중치 " +
          gain +
          " · 경쟁 회피 " +
          cost
        );
      })
      .filter(Boolean)
      .join("\n");
    if (pair.includes("failure") || pair.includes("evolution")) context.push("탐색 학습 시드 22");
    if (pair.includes("si")) context.push("자기개선 F-11 최종 전략 · 경기 중 LLM 호출 없음");
    if (pair.some(isPpo))
      context.push(
        isArchive
          ? "RL-11에서 개선 폭이 컸던 한 판 · 확률 표본 추출"
          : "로컬 방문 기억 PPO · 최대 확률 행동",
      );
    el("context").textContent = context.join(" / ");
    overrides = [];
    match.decisions.forEach((trace) =>
      trace.forEach((step, t) =>
        step.forEach((d, index) => {
          if (d?.override) overrides.push({ t, index });
        }),
      ),
    );
    overrides.sort((a, b) => a.t - b.t);
    el("intervention").hidden = !overrides.length;
    el("intervention").textContent = "다음 개입 · " + overrides.length + "건";
    const changes = new Map();
    match.teams.forEach((team, side) => {
      team.forEach((frame, t) =>
        frame.agents.forEach((agent, i) => {
          if (!t || agent[4] === team[t - 1].agents[i][4]) return;
          const name = (side ? "B" : "A") + "팀 " + (i + 1) + "번";
          const event = name + " " + outcomes[agent[4]] + " · 전리품 " + agent[3] + "개";
          changes.set(t, [...(changes.get(t) || []), event]);
        }),
      );
    });
    const ticks = [...changes.keys()].sort((a, b) => a - b);
    events = example ? scenes : ticks.map((t) => [t, t + "틱　" + changes.get(t).join(" / ")]);
    markers.replaceChildren();
    const stops = example ? [56, 99, 120, 140] : ticks;
    for (const t of stops) {
      const button = document.createElement("button");
      button.dataset.tick = t;
      const label = example
        ? { 56: "귀환", 99: "전원 탈출", 120: "소진" }[t]
        : changes.get(t)[0].split(" · ")[0];
      button.textContent = t === end ? "최종 결과" : t + "틱 · " + label;
      button.onclick = () => jump(t);
      markers.append(button);
    }
    jump(tick);
  }

  function load(tick = 0) {
    pause();
    if (!form.reportValidity()) return;
    const n = seed.valueAsNumber;
    const map = scenario.value === "auto" ? MATCHES[n]?.scenario || "loop" : scenario.value;
    el("error").hidden = true;
    try {
      const data = simulateMatch(n, map, ids());
      show(data, Math.min(tick, Math.max(...data.teams.map((team) => team.length)) - 1));
    } catch (error) {
      console.error(error);
      if (match?.ids) choose(...match.ids);
      el("error").textContent = "경기를 계산하지 못했습니다. 시드와 정책을 확인하세요.";
      el("error").hidden = false;
    }
  }
  function selectPair(left, right) {
    if (!form.reportValidity()) {
      choose(...match.ids);
      return;
    }
    choose(left, right);
    load();
  }
  preset.onchange = () => selectPair(...presets[Number(preset.value)].slice(1));
  selects.forEach((select) => (select.onchange = () => selectPair(...ids())));
  form.onsubmit = (event) => {
    event.preventDefault();
    load();
  };
  el("random").onclick = () => {
    do {
      seed.value = Math.floor(Math.random() * 2147483648);
    } while (seed.valueAsNumber === match.seed);
    load();
  };
  function inspect() {
    el("view-hint").textContent = {
      all: "흰 테두리로 표시한 에이전트의 다음 행동을 비교합니다.",
      vision: "밝은 영역은 현재 시야입니다. 시야 반경은 3칸입니다.",
      memory: "밝은 영역은 현재 시야, 중간 밝기는 과거 관측입니다. 이력은 관전자용입니다.",
    }[view.value];
    jump(slider.valueAsNumber);
  }
  agent.onchange = view.onchange = inspect;
  el("intervention").onclick = () => {
    const next =
      overrides.find(
        (item) =>
          item.t > slider.valueAsNumber ||
          (item.t === slider.valueAsNumber && item.index > Number(agent.value)),
      ) || overrides[0];
    agent.value = next.index;
    jump(next.t);
  };
  let previous;
  el("archive").onclick = () => {
    const open = match !== window.PPO_REPLAY;
    for (const input of [seed, scenario, preset, ...selects, el("apply"), el("random")])
      input.disabled = open;
    el("archive").textContent = open ? "자유 비교로 돌아가기" : "PPO 개입 기록 ↗";
    el("error").hidden = true;
    if (open) {
      previous = {
        pair: match.ids,
        seed: match.seed,
        map:
          scenario.value === "auto" && (MATCHES[match.seed]?.scenario || "loop") === match.scenario
            ? "auto"
            : match.scenario,
        tick: slider.valueAsNumber,
        agent: agent.value,
      };
      seed.value = PPO_REPLAY.seed;
      scenario.value = PPO_REPLAY.scenario;
      selects.forEach((select, i) =>
        select.replaceChildren(new Option(policyInfo[i ? "hybrid" : "ppo"][0], "archive")),
      );
      preset.add(new Option("PPO 개입 기록", "archive"));
      preset.value = "archive";
      show(PPO_REPLAY);
      agent.value = overrides[0].index;
      jump(overrides[0].t);
    } else {
      options();
      choose(...previous.pair);
      seed.value = previous.seed;
      scenario.value = previous.map;
      agent.value = previous.agent;
      load(previous.tick);
    }
  };
  el("weights").onchange = async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    try {
      if (file.size > 1500000) throw new Error();
      const model = JSON.parse(await file.text());
      if (!validWeights(model)) throw new Error();
      window.PPO_WEIGHTS = model;
      if (match === window.PPO_REPLAY) el("archive").click();
      const pair = match.ids;
      options();
      choose(...pair);
      el("weight-status").textContent =
        "불러오기 완료 · 규칙과 강화학습, 귀환 규칙 개입 프리셋 사용 가능";
    } catch {
      el("weight-status").textContent =
        "호환되지 않는 파일입니다. 방문 기억 PPO의 weights.json을 확인하세요.";
    }
    event.target.value = "";
  };
  el("example").onclick = () => {
    if (match === window.PPO_REPLAY) el("archive").click();
    scenario.value = "auto";
    seed.value = 9015;
    selectPair("fm", "failure");
    jump(end);
    form.scrollIntoView({ block: "start" });
  };
  document.addEventListener("visibilitychange", pause);
  window.addEventListener("hashchange", pause);
  options();
  choose("greedy", "fm");
  form.hidden = el("controls").hidden = false;
  load(55);
  inspect();
}

if (window.MATCHES) replay();

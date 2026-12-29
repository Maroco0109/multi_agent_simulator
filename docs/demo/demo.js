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

function draw(ctx, match, frames, tick, focus, mode, trace) {
  const frame = frames[tick];
  const cell = (x, y) => y * 20 + x;
  const observation = trace?.[tick]?.[focus]?.observation;
  const visible = new Set(observation?.tiles.map(([x, y]) => cell(x, y)));
  const resources = new Set(observation?.resources.map(([x, y]) => cell(x, y)));
  const peers = new Set(observation?.peers.map(([id]) => id));
  const [ox, oy, , , observerStatus] = frame.agents[focus];
  const canSee = (x, y) =>
    trace
      ? visible.has(cell(x, y))
      : observerStatus === "ACTIVE" && Math.abs(ox - x) + Math.abs(oy - y) <= 3;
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
    if (mode !== "all" && !(trace ? resources.has(cell(x, y)) : canSee(x, y))) continue;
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
    const seen = new Set();
    if (mode === "memory") {
      for (let t = 0; t < tick; t++) {
        if (trace) {
          trace[t]?.[focus]?.observation.tiles.forEach(([x, y]) => seen.add(cell(x, y)));
          continue;
        }
        const [x, y, , , status] = frames[t].agents[focus];
        if (status !== "ACTIVE") continue;
        for (let dy = -3; dy <= 3; dy++)
          for (let dx = -3; dx <= 3; dx++) {
            if (Math.abs(dx) + Math.abs(dy) <= 3 && x + dx >= 0 && x + dx < 20)
              seen.add(cell(x + dx, y + dy));
          }
      }
    }
    for (let row = 0; row < 20; row++)
      for (let col = 0; col < 20; col++) {
        ctx.fillStyle = canSee(col, row)
          ? "#66efc125"
          : seen.has(cell(col, row))
            ? "#06101e88"
            : "#050b15";
        ctx.fillRect(col * 40, row * 40, 40, 40);
      }
  }
  frame.agents.forEach(([x, y, , , status], i) => {
    if (mode !== "all" && i !== focus) {
      const visiblePeer = trace ? peers.has(match.agentIds[i]) : canSee(x, y);
      if (!visiblePeer) return;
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
  const exhausted = frame.agents.filter((a) => a[4] === "EXHAUSTED").length;
  return (
    `<div class="points"><div class="score">${frame.score}<span> / 180</span></div>
    <span>${escaped}/3 탈출${exhausted ? " · " + exhausted + "명 소진" : ""}</span></div>` +
    frame.agents
      .map(([x, y, energy, loot, status], i) => {
        const label = status === "ACTIVE" ? "진행 중" : outcomes[status];
        return `<div style="--agent:${colors[i]}"><div class="stat"><b>● ${i + 1}번</b><span>${label}</span></div>
      <div class="energy"><i style="width:${energy}%"></i></div>
      <div class="position">(${x}, ${y}) · 에너지 ${energy} · 전리품 ${loot}개</div></div>`;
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
const origins = {
  portfolio: "공통 경기 재생",
  archive: "PPO 평가 기록 재생",
  free: "브라우저 계산",
};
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
  const boards = [...document.querySelectorAll(".team")];
  const markers = document.querySelector(".markers");
  const seed = el("seed");
  const scenario = el("scenario");
  const form = el("seed-form");
  const selects = [...document.querySelectorAll(".policy")];
  const names = [el("policy-a"), el("policy-b")];
  const explains = [...document.querySelectorAll(".explain")];
  const decisions = [...document.querySelectorAll(".decision")];
  const resolutions = [...document.querySelectorAll(".resolution")];
  const modeButtons = [...document.querySelectorAll("[data-mode]")];
  const opponentButtons = [...document.querySelectorAll("[data-opponent]")];
  const preset = el("preset");
  const agent = el("agent");
  const view = el("view");
  const speed = el("speed");
  const slider = el("time");
  const baseView = { agent: "1", view: "all", speed: "10", playing: false };
  const comparisonError = "공통 경기 기록을 불러오지 못했습니다.";
  const states = {
    portfolio: { ...baseView, tick: 85, opponent: "si" },
    archive: { ...baseView, tick: null },
    free: { ...baseView, tick: 55, seed: 9000, scenario: "auto", pair: ["greedy", "fm"] },
  };
  let mode, match, end, events, timer, firstTeam, firstAgents;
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
    el("finish").disabled = tick === end;
    markers
      .querySelectorAll("button")
      .forEach((button) => button.setAttribute("aria-pressed", Number(button.dataset.tick) === tick));

    const focus = Number(agent.value);
    const compare = mode === "portfolio";
    const row = match.decisions.map((trace) => trace[tick]?.[focus]);
    const differs = compare && row.every(Boolean) && row[0].action !== row[1].action;
    match.teams.forEach((team, i) => {
      const last = team.length - 1;
      const t = Math.min(tick, last);
      const d = row[i];
      const label = focus + 1 + "번 · ";
      const trace = compare ? match.decisions[i] : undefined;
      draw(boards[i].querySelector("canvas").getContext("2d"), match, team, t, focus, view.value, trace);
      decisions[i].classList.toggle("intervened", Boolean(d?.override));
      decisions[i].classList.toggle("differs", differs);
      if (d && compare) {
        decisions[i].textContent = label + (tick + 1) + "틱 명령 · " + verbs[d.action];
      } else if (d) {
        decisions[i].textContent =
          label + (tick + 1) + "틱 " + (d.override ? "규칙 개입 · " : "") +
          verbs[d.action] + (d.collision ? " → 충돌로 대기" : "") + " · " + d.reason;
      } else {
        const stopped = outcomes[team[t].agents[focus][4]];
        decisions[i].textContent = label + (stopped ? stopped + " · " : "") + "행동 종료";
      }
      if (compare) showResolution(resolutions[i], trace[tick - 1]?.[focus], tick, last);
      boards[i].querySelector(".stats").innerHTML = stats(team[t]);
    });
    if (compare) showComparison(tick, focus, differs);
    const recent = events.filter(([start]) => start <= tick).at(-1);
    el("story").textContent = recent
      ? recent[1]
      : "두 팀은 같은 위치와 자원으로 시작합니다. ±1틱으로 이동하거나 시간 막대에서 방향키를 누르세요.";
    if (tick === end || !timer) pause();
  }

  function showResolution(panel, previous, tick, last) {
    const collision = tick <= last && previous?.collision;
    panel.classList.toggle("collision", Boolean(collision));
    if (tick > last) {
      panel.textContent = last + "틱에 경기 종료 · 마지막 상태 유지";
    } else if (previous) {
      const outcome = collision ? "충돌로 대기" : previous.outcome === "SUCCESS" ? "처리 완료" : previous.outcome;
      panel.textContent =
        tick + "틱 결과 · " + verbs[previous.action] + " → " + verbs[previous.applied] + " · " + outcome;
    } else {
      panel.textContent = tick === 0 ? "경기 시작 · 아직 처리한 명령 없음" : "이 틱에 처리한 명령 없음";
    }
  }

  function showComparison(tick, focus, differs) {
    const firstAgent = firstAgents[focus];
    const teamButton = el("first-team");
    const agentButton = el("first-agent");
    teamButton.disabled = !firstTeam;
    agentButton.disabled = !firstAgent;
    teamButton.textContent = firstTeam
      ? "팀 첫 차이 · " + (firstTeam.tick + 1) + "틱"
      : "팀 명령 차이 없음";
    const agentDifference = firstAgent ? "첫 차이 " + (firstAgent.tick + 1) + "틱" : "명령 차이 없음";
    agentButton.textContent = (focus + 1) + "번 · " + agentDifference;
    const relation = Portfolio.compareObservation(match, tick, focus);
    const notes = {
      same: "현재 관측값 일치 · 정책별 내부 기억은 다를 수 있습니다.",
      different: "현재 관측값이 다릅니다.",
      inactive: "한쪽 이상에서 다음 명령이 없어 이 틱은 비교할 수 없습니다.",
    };
    el("comparison-note").textContent =
      (relation === "inactive" ? "" : differs ? "다음 명령이 다릅니다. " : "다음 명령이 같습니다. ") + notes[relation];
  }

  function play() {
    pause();
    if (slider.valueAsNumber === end) render(0);
    el("play").textContent = "Ⅱ 일시정지";
    timer = setInterval(() => render(slider.valueAsNumber + 1), 1000 / speed.value);
  }

  function jump(tick) {
    pause();
    render(tick);
  }

  el("play").onclick = () => (timer ? pause() : play());
  el("reset").onclick = () => jump(0);
  speed.onchange = () => {
    if (timer) play();
  };
  slider.oninput = () => jump(slider.valueAsNumber);
  el("prev").onclick = () => jump(slider.valueAsNumber - 1);
  el("next").onclick = () => jump(slider.valueAsNumber + 1);
  el("finish").onclick = () => jump(end);

  function show(data, tick = 0) {
    match = data;
    end = Math.max(...match.teams.map((team) => team.length)) - 1;
    slider.max = end;
    const map = match.scenario === "loop" ? "순환형" : "분기형";
    el("current").textContent = map + " · 시드 " + match.seed + " · " + origins[mode];
    const pair = mode === "archive" ? ["ppo", "hybrid"] : match.ids;
    el("result").textContent =
      "시드 " + match.seed + " 최종 점수 · " +
      match.teams.map((team, i) => policyInfo[pair[i]][0] + " " + team.at(-1).score + "점").join(" / ") + ". ";
    const example =
      mode === "free" && match.seed === 9000 && match.scenario === "loop" && pair.join() === "fm,failure";
    names.forEach((name, i) => {
      const id = pair[i];
      name.textContent = policyInfo[id][0] + (mode === "portfolio" && id === "si" ? " F-11" : "");
      explains[i].textContent =
        mode === "portfolio" && id === "ppo"
          ? "방문 기억 PPO v2가 선택한 평가 당시의 명령을 재생합니다."
          : policyInfo[id][1];
    });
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
    if (mode === "portfolio") {
      context.push(pair.includes("si") ? "기본 FM과 F-11은 시연용 실행 기록" : "기본 FM은 시연용 실행 기록");
      if (pair.includes("ppo")) context.push("PPO는 RL-11 평가 기록 · 학습 시드 11 · 확률 표본 추출");
      firstTeam = Portfolio.firstDifference(match);
      firstAgents = match.agentIds.map((_, index) => Portfolio.firstDifference(match, index));
    } else if (mode === "archive") {
      context.push("RL-11에서 개선 폭이 컸던 한 판 · 확률 표본 추출");
    } else if (pair.some(isPpo)) {
      context.push("로컬 방문 기억 PPO · 최대 확률 행동");
    }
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
    if (mode === "archive" && tick === null) {
      const first = overrides[0];
      if (first) agent.value = String(first.index);
      tick = first?.t ?? 0;
    }
    const target = mode === "portfolio" ? Portfolio.clamp(tick, end) : Math.min(tick, end);
    const clampNote = el("clamp-note");
    clampNote.hidden = target === tick;
    clampNote.textContent = target === tick ? "" : target + "틱까지 기록되어 마지막 틱으로 이동했습니다.";
    jump(target);
  }

  function calculateFree(input) {
    const map = input.scenario === "auto" ? MATCHES[input.seed]?.scenario || "loop" : input.scenario;
    return simulateMatch(input.seed, map, input.pair);
  }

  function showError(message = "경기를 계산하지 못했습니다. 시드와 정책을 확인하세요.") {
    el("error").textContent = message;
    el("error").hidden = false;
  }

  function load() {
    pause();
    if (!form.reportValidity()) return;
    const input = { seed: seed.valueAsNumber, scenario: scenario.value, pair: ids() };
    el("error").hidden = true;
    try {
      const data = calculateFree(input);
      Object.assign(states.free, input);
      show(data);
    } catch (error) {
      console.error(error);
      choose(...states.free.pair);
      showError();
    }
  }

  function selectPair(left, right) {
    if (!form.reportValidity()) {
      choose(...states.free.pair);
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

  function viewHint() {
    el("view-hint").textContent = {
      all: "흰 테두리로 표시한 에이전트의 다음 명령을 비교합니다.",
      vision: "밝은 영역은 현재 시야입니다. 팀 상태는 관전자 정보입니다.",
      memory: "밝은 영역은 현재 시야, 중간 밝기는 과거 관측입니다. 관전자용 이력입니다.",
    }[view.value];
  }

  view.onchange = () => {
    viewHint();
    jump(slider.valueAsNumber);
  };
  agent.onchange = () => jump(slider.valueAsNumber);
  el("intervention").onclick = () => {
    const next =
      overrides.find(
        (item) =>
          item.t > slider.valueAsNumber ||
          (item.t === slider.valueAsNumber && item.index > Number(agent.value)),
      ) || overrides[0];
    if (!next) return;
    agent.value = String(next.index);
    jump(next.t);
  };

  function selectMode(nextMode) {
    if (mode === nextMode) return true;
    const next = states[nextMode];
    let data;
    try {
      if (nextMode === "free") data = calculateFree(next);
      else if (nextMode === "archive") data = PPO_REPLAY;
      else data = window.Portfolio.match(window.PORTFOLIO_REPLAY, next.opponent);
    } catch (error) {
      console.error(error);
      if (nextMode === "portfolio") showError(comparisonError);
      else if (nextMode === "archive") showError("PPO 개입 기록을 불러오지 못했습니다.");
      else showError();
      return false;
    }
    if (mode) {
      Object.assign(states[mode], {
        tick: slider.valueAsNumber,
        agent: agent.value,
        view: view.value,
        speed: speed.value,
        playing: Boolean(timer),
      });
    }
    mode = nextMode;
    form.hidden = mode !== "free";
    el("comparison").hidden = mode !== "portfolio";
    el("controls").hidden = false;
    el("error").hidden = true;
    selects.forEach((select) => (select.hidden = mode !== "free"));
    names.forEach((name) => (name.hidden = mode === "free"));
    resolutions.forEach((line) => (line.hidden = mode !== "portfolio"));
    modeButtons.forEach((button) =>
      button.setAttribute("aria-pressed", button.dataset.mode === mode),
    );
    if (mode === "free") {
      options();
      choose(...next.pair);
      seed.value = next.seed;
      scenario.value = next.scenario;
    }
    agent.value = next.agent;
    view.value = next.view;
    speed.value = next.speed;
    viewHint();
    show(data, next.tick);
    if (next.playing && slider.valueAsNumber < end && !document.hidden) play();
    return true;
  }

  modeButtons.forEach((button) => (button.onclick = () => selectMode(button.dataset.mode)));
  opponentButtons.forEach((button) => {
    button.onclick = () => {
      const opponent = button.dataset.opponent;
      if (states.portfolio.opponent === opponent) return;
      let data;
      try {
        data = window.Portfolio.match(window.PORTFOLIO_REPLAY, opponent);
      } catch (error) {
        console.error(error);
        showError(comparisonError);
        return;
      }
      el("error").hidden = true;
      states.portfolio.opponent = opponent;
      opponentButtons.forEach((item) => item.setAttribute("aria-pressed", item === button));
      show(data, slider.valueAsNumber);
    };
  });
  el("first-team").onclick = () => {
    if (!firstTeam) return;
    agent.value = String(firstTeam.index);
    jump(firstTeam.tick);
  };
  el("first-agent").onclick = () => {
    const first = firstAgents[Number(agent.value)];
    if (first) jump(first.tick);
  };
  let weightRequest = 0;
  el("weights").onchange = async (event) => {
    const input = event.target;
    const file = input.files[0];
    if (!file) return;
    const request = ++weightRequest;
    input.value = "";
    try {
      if (file.size > 1500000) throw new Error();
      const model = JSON.parse(await file.text());
      if (request !== weightRequest) return;
      if (!validWeights(model)) throw new Error();
      const previous = window.PPO_WEIGHTS;
      window.PPO_WEIGHTS = model;
      if (mode === "free") {
        try {
          if (states.free.pair.some(isPpo)) show(calculateFree(states.free), slider.valueAsNumber);
        } catch (error) {
          window.PPO_WEIGHTS = previous;
          throw error;
        }
        const pair = ids();
        options();
        choose(...pair);
      }
      el("weight-status").textContent =
        "불러오기 완료 · 시드로 직접 실행에서 PPO 정책 선택 가능";
    } catch {
      if (request !== weightRequest) return;
      el("weight-status").textContent =
        "호환되지 않는 파일입니다. 방문 기억 PPO의 weights.json을 확인하세요.";
    }
  };
  el("example").onclick = () => {
    if (!selectMode("free")) return;
    scenario.value = "auto";
    seed.value = 9015;
    selectPair("fm", "failure");
    jump(end);
    form.scrollIntoView({ block: "start" });
  };
  document.addEventListener("visibilitychange", pause);
  window.addEventListener("hashchange", pause);
  opponentButtons.forEach((button) =>
    button.setAttribute("aria-pressed", button.dataset.opponent === states.portfolio.opponent),
  );
  if (!selectMode("portfolio") && selectMode("free")) {
    showError(comparisonError + " 시드로 직접 실행을 열었습니다.");
  }
}

if (window.MATCHES) replay();

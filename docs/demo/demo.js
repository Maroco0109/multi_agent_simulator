"use strict";

const choices = document.querySelectorAll(".choices button");
choices.forEach((button, index) => {
  button.onclick = () => {
    choices.forEach(item => item.setAttribute("aria-pressed", item === button));
    const values = index ? [39.60, 87.52] : [11.48, 46.28];
    document.querySelectorAll("#chart b").forEach((label, i) => {
      label.textContent = values[i].toFixed(2) + "%";
      document.querySelectorAll("#chart i")[i].style.width = label.textContent;
    });
  };
});

const colors = ["#83baff", "#ff96bc", "#c3a2ff"];
const center = n => 40 * n + 20;

function draw(ctx, match, frames, tick) {
  const frame = frames[tick];
  ctx.fillStyle = "#091421";
  ctx.fillRect(0, 0, 800, 800);
  match.grid.forEach((row, y) => [...row].forEach((tile, x) => {
    ctx.fillStyle = tile === "#" ? "#354a63" : "#101f31";
    ctx.fillRect(x * 40 + 2, y * 40 + 2, 36, 36);
    if (tile === "E") {
      ctx.strokeStyle = "#66efc1";
      ctx.lineWidth = 6;
      ctx.strokeRect(x * 40 + 4, y * 40 + 4, 32, 32);
    }
  }));
  for (const id of frame.remaining) {
    const [x, y, kind] = match.items[id];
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
  frame.agents.forEach(([x, y, , , status], i) => {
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
  const escaped = frame.agents.filter(a => a[4] === "EXTRACTED").length;
  return `<div class="points"><div class="score">${frame.score}<span> / 180</span></div>
    <span>${escaped}/3 탈출</span></div>` + frame.agents.map(([x, y, energy, loot, status], i) => {
    const label = status === "ACTIVE" ? "에너지 " + energy : outcomes[status];
    return `<div style="--agent:${colors[i]}"><div class="stat"><b>● ${i+1}번</b><span>${label}</span></div>
      <div class="energy"><i style="width:${energy}%"></i></div>
      <div class="position">(${x}, ${y}) · 전리품 ${loot}개</div></div>`;
  }).join("");
}

const outcomes = {EXTRACTED:"탈출", EXHAUSTED:"소진", TIMED_OUT:"시간 초과"};
const scenes = [
  [0, "두 팀 모두 탐색할 곳과 출구를 기억하는 FM 전략을 씁니다. 시작 위치와 자원은 같습니다."],
  [53, "B팀 3번이 전리품 4개를 들고 먼저 탈출했습니다. 분홍색 2번의 귀환 경로를 따라가 보세요."],
  [56, "B팀 2번도 전리품 4개를 들고 탈출해 60점을 더했습니다. A팀 2번은 여전히 탐색 중입니다."],
  [90, "A팀에서 처음으로 1번이 탈출해 70점을 얻었습니다."],
  [99, "B팀은 전원 탈출해 180점으로 경기를 마쳤습니다. A팀은 두 명이 남았습니다."],
  [120, "A팀 2번은 출구 세 칸 앞에서 에너지를 모두 써서 전리품 3개를 점수로 바꾸지 못했습니다."],
  [140, "A팀 3번도 에너지가 소진됐습니다. A팀은 1명 탈출로 70점, B팀은 3명 탈출로 180점을 얻었습니다."]
];

function replay() {
  const el = id => document.getElementById(id);
  const boards = document.querySelectorAll(".team");
  const markers = document.querySelector(".markers");
  const seed = el("seed");
  const scenario = el("scenario");
  const form = el("seed-form");
  let match, end, events, timer;

  const slider = el("time");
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
    markers.querySelectorAll("button").forEach(button => button.setAttribute("aria-pressed", Number(button.dataset.tick) === tick));
    match.teams.forEach((team, i) => {
      const t = Math.min(tick, team.length - 1);
      draw(boards[i].querySelector("canvas").getContext("2d"), match, team, t);
      boards[i].querySelector(".stats").innerHTML = stats(team[t]);
    });
    const recent = events.filter(([start]) => start <= tick).at(-1);
    el("story").textContent = recent ? recent[1] : "두 팀은 같은 위치와 자원으로 시작합니다. ±1틱으로 이동하거나 시간 막대에서 방향키를 누르세요.";
    if (tick === end || !timer) pause();
  }

  function play() {
    pause();
    if (slider.valueAsNumber === end) render(0);
    el("play").textContent = "Ⅱ 일시정지";
    timer = setInterval(() => render(slider.valueAsNumber + 1), 1000 / el("speed").value);
  }

  el("play").onclick = () => timer ? pause() : play();
  el("reset").onclick = () => { pause(); render(0); };
  el("speed").onchange = () => { if (timer) play(); };
  slider.oninput = () => { pause(); render(slider.valueAsNumber); };
  function jump(tick) {
    pause();
    render(tick);
  }
  el("prev").onclick = () => jump(slider.valueAsNumber - 1);
  el("next").onclick = () => jump(slider.valueAsNumber + 1);

  function show(data, tick = 0) {
    match = data;
    end = Math.max(...match.teams.map(team => team.length)) - 1;
    slider.max = end;
    const map = match.scenario === "loop" ? "순환형" : "분기형";
    el("current").textContent = map + " · 시드 " + match.seed +
      (match === MATCHES[match.seed] ? " · 평가 기록" : " · 브라우저 계산");
    const scores = match.teams.map(team => team.at(-1).score);
    el("result").textContent = "시드 " + match.seed + " 최종 점수는 A팀 " + scores[0] + "점, B팀 " + scores[1] + "점입니다. ";
    const example = match.seed === 9000 && match.scenario === "loop";
    const changes = new Map();
    match.teams.forEach((team, side) => {
      team.forEach((frame, t) => frame.agents.forEach((agent, i) => {
        if (!t || agent[4] === team[t-1].agents[i][4]) return;
        const name = (side ? "B" : "A") + "팀 " + (i+1) + "번";
        const event = name + " " + outcomes[agent[4]] + " · 전리품 " + agent[3] + "개";
        changes.set(t, [...(changes.get(t) || []), event]);
      }));
    });
    const ticks = [...changes.keys()].sort((a,b) => a-b);
    events = example ? scenes : ticks.map(t => [t, t + "틱　" + changes.get(t).join(" / ")]);
    markers.replaceChildren();
    const stops = example ? [56,99,120,140] : ticks;
    for (const t of stops) {
      const button = document.createElement("button");
      button.dataset.tick = t;
      const label = example ? {56:"귀환",99:"전원 탈출",120:"소진"}[t] : changes.get(t)[0].split(" · ")[0];
      button.textContent = t === end ? "최종 결과" : t + "틱 · " + label;
      button.onclick = () => jump(t);
      markers.append(button);
    }
    jump(tick);
  }

  function load() {
    pause();
    const n = seed.valueAsNumber;
    const stored = MATCHES[n];
    const map = scenario.value === "auto" ? (stored?.scenario || "loop") : scenario.value;
    el("error").hidden = true;
    if (stored?.scenario === map) {
      show(stored);
      return;
    }
    try {
      show(simulateMatch(n, map));
    } catch (error) {
      console.error(error);
      el("error").textContent = "경기를 계산할 수 없습니다. 페이지를 새로고침하거나 평가 시드 9000–9029를 선택하세요.";
      el("error").hidden = false;
    }
  }

  form.onsubmit = event => { event.preventDefault(); load(); };
  el("random").onclick = () => {
    const size = Number(seed.max) - Number(seed.min) + 1;
    let next;
    do { next = Number(seed.min) + Math.floor(Math.random() * size); } while (next === match.seed);
    seed.value = next;
    load();
  };
  el("example").onclick = () => {
    scenario.value = "auto";
    seed.value = 9015;
    load();
    jump(end);
    form.scrollIntoView({block:"start"});
  };
  document.addEventListener("visibilitychange", pause);
  window.addEventListener("hashchange", pause);
  show(MATCHES[9000], 55);
  form.hidden = el("controls").hidden = false;
  if (window.makeWorld && window.makePolicy && window.simulateMatch && window.MAPS) {
    seed.min = 0;
    seed.max = 2147483647;
    scenario.hidden = false;
    el("range").textContent = "시드 0–2147483647 · 자동은 평가 맵 또는 순환형";
  }
}

if (window.MATCHES) replay();

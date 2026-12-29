"use strict";
const get = selector => document.querySelector(selector);
const labels = {A:"무통신", B:"제한 통신", D:"최초 입찰", E:"재배정"};
const colors = {A:"#63c1ff", B:"#ffb166", C:"#b591ff"};
const slider = get("#tick");
const boards = [0, 1].map(() => {
  const card = get("template").content.firstElementChild.cloneNode(true);
  get(".boards").append(card);
  return card;
});
let groups, timer;

function draw(canvas, frame) {
  const ctx = canvas.getContext("2d");
  const cell = canvas.width / cooperation.tiles.length;
  const center = i => (i + .5) * cell;
  ctx.fillStyle = "#101b29";
  ctx.fillRect(0,0,600,600);
  cooperation.tiles.forEach((row,y) => row.forEach((tile,x) => {
    if (tile === "WALL") return;
    ctx.fillStyle = tile === "EXIT" ? "#28a677" : "#2b4054";
    ctx.fillRect(x*cell,y*cell,cell-1,cell-1);
  }));
  function dot([x,y], radius, color) {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(center(x),center(y),radius,0,2*Math.PI);
    ctx.fill();
  }
  frame.supplies.forEach(p => dot(p,4,"#66efc1"));
  ctx.strokeStyle = "#ffd166";
  ctx.lineWidth = 4;
  if (frame.pair) {
    ctx.beginPath();
    frame.pair.forEach(name => {
      const [x,y] = frame.agents[name];
      ctx.lineTo(center(x),center(y));
    });
    ctx.stroke();
  }
  ctx.strokeRect(frame.cargo[0]*cell+1,frame.cargo[1]*cell+1,cell-3,cell-3);
  ctx.font = "bold 18px system-ui";
  ctx.textAlign = "center";
  Object.entries(frame.agents).forEach(([name,p]) => {
    dot(p,12,colors[name]);
    ctx.fillStyle = "#09121d";
    ctx.fillText(name,center(p[0]),center(p[1])+6);
  });
}

function show(value) {
  slider.value = value;
  const tick = Number(slider.value);
  get("output").textContent = tick + " / " + slider.max + "틱";
  boards.forEach((card,i) => {
    const group = groups[i], frames = cooperation.runs[group];
    const t = Math.min(tick,frames.length), frame = frames[t-1];
    const title = group + "군 · " + labels[group];
    card.querySelector("h3").textContent = title;
    const canvas = card.querySelector("canvas");
    canvas.setAttribute("aria-label", title + " " + t + "틱 지도");
    draw(canvas,frame);
    const result = frame.end === "DELIVERED" ? "배송 완료" : "인원 부족";
    const status = frame.departed.length ? frame.departed.join() + " 이탈" :
      frame.pair ? frame.pair.join("·") + " 운반 중" : "개별 이동";
    card.querySelector(".state").textContent = t + "틱 · " + (frame.end ? result : status);
    card.querySelector(".remaining").textContent = "에너지　" + Object.entries(frame.agents)
      .map(([id,p]) => id + " " + p[2]).join("　");
    card.querySelector(".messages").textContent = "발신　" + (frame.sent.map(
      ([id,kind,target]) => id + " " + kind + (target ? " → " + target : "")).join(", ") || "없음");
  });
  if (tick === Number(slider.max)) pause();
}

function pause() {
  clearInterval(timer);
  timer = null;
  get("#play").textContent = "재생";
}
function seek(tick) { pause(); show(tick); }
function select(dropout, tick) {
  groups = dropout ? ["D","E"] : ["A","B"];
  slider.max = Math.max(...groups.map(g => cooperation.runs[g].length));
  get("#normal").setAttribute("aria-pressed", String(!dropout));
  get("#dropout").setAttribute("aria-pressed", String(dropout));
  get("#story").textContent = dropout
    ? "40틱에 A가 이탈합니다. E군은 43틱에 새 배정을 보내지만 출구 앞을 오가다 운반 인원이 부족해집니다."
    : "두 팀 모두 69틱에 화물을 듭니다. 71틱에 무통신 팀은 오른쪽으로, 통신 팀은 출구가 있는 아래쪽으로 이동합니다.";
  const scenes = dropout ? [[40,"이탈"],[43,"배정 발신"],[73,"D군 배송"],[86,"경로 반복"]]
    : [[69,"결합"],[71,"방향 분기"],[73,"B군 배송"]];
  get(".events").replaceChildren();
  for (const [tick,name] of [[1,"시작"],...scenes,[Number(slider.max),"종료"]]) {
    const button = document.createElement("button");
    button.textContent = tick + " · " + name;
    button.onclick = () => seek(tick);
    get(".events").append(button);
  }
  seek(tick ?? scenes[0][0]);
}
get("#normal").onclick = () => select(false);
get("#dropout").onclick = () => select(true);
slider.oninput = () => seek(slider.value);
get("#prev").onclick = () => seek(Number(slider.value)-1);
get("#next").onclick = () => seek(Number(slider.value)+1);
get("#play").onclick = () => {
  if (timer) return pause();
  if (slider.value === slider.max) show(1);
  get("#play").textContent = "정지";
  timer = setInterval(() => show(Number(slider.value)+1),300);
};
function openScene() {
  const hash = window.location.hash;
  if (hash === "#dropout-43") select(true, 43);
  else if (hash === "#normal-71") select(false, 71);
  else select(false);
}
window.addEventListener("hashchange", openScene);
openScene();

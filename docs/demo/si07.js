"use strict";
const el = id => document.getElementById(id);
const { rounds, metrics, paired } = window.SI07;
const labels = ["보급 기준", "귀환 전리품", "긴급 귀환 기준", "탐색 가중치", "경쟁 회피"];
const methods = {none:"이력 없음", recent:"최근", similar:"유사", counterexample:"반례"};
const reasons = {
  accept:"총점이 오르고 탈출 인원과 지형별 기준을 충족해 채택했습니다.",
  fewer_escapes:"탈출 인원이 줄어 기존 전략을 유지했습니다.",
  terrain_drop:"특정 지형에서 판당 평균이 10점 넘게 하락해 기존 전략을 유지했습니다.",
  lower_score:"총점이 낮아 기존 전략을 유지했습니다.",
  tie:"총점이 같아 기존 전략을 유지했습니다.",
  error:"제안 오류로 전략을 유지했습니다."
};
const signed = n => n > 0 ? "+" + n : String(n);
let step;
let preview = false;

function showRound() {
  const history = rounds.filter(r => r.arm === el("arm").value && r.seed === Number(el("seed").value));
  const row = history[step - 1];
  const previous = history.find(r => r.decision === "accept" && r.version === row.version - 1);
  const version = row.version - Number(preview);
  const active = preview ? previous?.active ?? history[0].parent : row.active;
  const accepted = row.decision === "accept";
  el("steps").replaceChildren(...history.map(r => {
    const button = document.createElement("button");
    const ok = r.decision === "accept";
    button.innerHTML = r.step + '<span class="' + (ok ? "yes" : "no") + '">' + (ok ? "채택" : "기각") + '</span>';
    button.setAttribute("aria-pressed", r.step === step);
    button.onclick = () => { step = r.step; preview = false; showRound(); el("steps").children[step-1].focus({preventScroll:true}); };
    return button;
  }));
  const i = row.candidate?.findIndex((v,k) => v !== row.parent[k]);
  el("change").textContent = step + "회차　" + (row.candidate ? labels[i] + " " + row.parent[i] + " → " + row.candidate[i] : "제안 오류");
  el("status").textContent = (accepted ? "채택" : "기각") + " · 기록 v" + row.version;
  el("status").className = accepted ? "yes" : "no";
  const values = [["검증 총점 차이",signed(row.score_delta)],["탈출 인원 차이",signed(row.escape_delta)],
    ["모델 호출",row.elapsed_ms === null ? "없음" : (row.elapsed_ms/1000).toFixed(2) + "초"],
    [preview ? "롤백 미리보기" : "활성 전략","v" + version]];
  el("numbers").replaceChildren(...values.map(([name,value]) => {
    const box = document.createElement("div"), b = document.createElement("b");
    b.textContent = value; box.append(name,b); return box;
  }));
  el("reason").textContent = reasons[row.decision];
  const method = row.method || ({D:"recent", E:"similar"}[row.arm] ?? "none");
  el("memory").textContent = "경험 검색 · " + methods[method] + (row.recall.length ? "　참고한 회차 " + row.recall.join(", ") : "")
    + (row.inputs ? "　입력 " + row.inputs + " / 출력 " + row.outputs + " 토큰" : "");
  el("genes").innerHTML = "<tr><th>변수</th><th>기존</th><th>후보</th><th>" + (preview ? "미리보기" : "적용") + "</th></tr>" +
    labels.map((label,k) => '<tr class="' + (k === i ? "yes" : "") + '"><th>' + label + "</th><td>" + row.parent[k] + "</td><td>" + (row.candidate?.[k] ?? "–") + "</td><td>" + active[k] + "</td></tr>").join("");
  el("rollback").disabled = !row.version;
  el("rollback").textContent = preview ? "원본 복원" : row.version ? "v" + (row.version-1) + " 롤백 미리보기" : "이전 버전 없음";
  el("note").textContent = (preview ? "미리보기" : "활성") + " v" + version + "　[" + active.join(", ") + "]";
}
function showMatch(gain) {
  el("gain").setAttribute("aria-pressed",gain);
  el("loss").setAttribute("aria-pressed",!gain);
  el("match").textContent = gain ? "분기 지형 730301　90 → 180점　탈출 2 → 3명" : "기본 지형 730002　100 → 50점　탈출 2 → 1명";
  el("replay").src = gain ? "si07-success.mp4" : "si07-failure.mp4";
}
function showMetrics() {
  const names = {FM:"고정 FM"};
  for (const option of el("arm").options) names[option.value] = option.text;
  el("bars").replaceChildren(...metrics.filter(r => r.terrain === el("terrain").value).map(r => {
    const bar = document.createElement("div");
    bar.className = "bar";
    bar.innerHTML = '<b>' + names[r.arm] + '</b><div class="track"><div style="width:' + r.score / 1.8 + '%"></div></div><span>' + r.score.toFixed(2) + '</span><span>' + (100*r.escape_rate).toFixed(1) + '%</span>';
    return bar;
  }));
  const fa = paired.find(r => r.pair === "F-A");
  el("finding").textContent = "전체 60개 배치에서 F와 E는 모두 동점이었습니다. 무작위 탐색 A 대비 F의 평균 차이는 +" + fa.delta.toFixed(2) + "점입니다. 95% 신뢰구간 [" + fa.low.toFixed(2) + ", +" + fa.high.toFixed(2) + "]에 0이 포함돼 우위를 확인하지 못했습니다.";
}
el("rollback").onclick = () => { preview = !preview; showRound(); };
el("arm").onchange = el("seed").onchange = () => { preview = false; showRound(); };
el("gain").onclick = () => showMatch(true);
el("loss").onclick = () => showMatch(false);
el("terrain").onchange = showMetrics;
function openScene() {
  el("arm").value = "F";
  el("seed").value = "11";
  step = window.location.hash === "#f11-1" ? 1 : 4;
  preview = false;
  showRound();
  showMatch(true);
}
window.addEventListener("hashchange", openScene);
openScene();
showMetrics();

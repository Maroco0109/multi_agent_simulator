# CO-04 · 부분 관측 협력 정책

[5차 계획](../FIFTH_ADVANCED_PLAN.md)의 실험군 A~F를 같은 [틱 실행기](../../src/mas_sandbox/runner/cooperation.py)에서 구동한다. 매 판 `make_team`으로 새 정책 세 개와 통신 한도를 만든다. 좌석 이름 A·B·C와 실험군 이름 A~F는 별개다.

## 직접 실행

저장소 루트에서 다음 코드를 실행하면 고정 맵의 재배정을 확인할 수 있다. 7틱 시작에 지원자 B가 이탈한다.

```sh
uv run python - <<'PY'
from pathlib import Path
from mas_sandbox.core.communication import RadioState
from mas_sandbox.runner.cooperation import advance, make_team
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.scenarios.cooperation_maps import parse_world

config = load_cooperation_config(Path("configs/cooperation.toml"))
spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text(), seed=42)
team, limits = make_team("E", config, seed=42)
radio = RadioState()
while state.reason is None:
    frame = advance(spec, state, radio, team, limits,
                    departures=("B",) if state.tick == 6 else ())
    state, radio = frame.state, frame.radio
    print(state.tick, state.cargo, state.pair, state.reason,
          [(m.sender, m.kind, m.target) for m in radio.pending])
PY
```

기본 설정에서 4틱에 A가 B를 선정하고 5틱에 결합한다. 7틱에는 화물이 (3, 2)에 남는다. A는 진행이 관측되지 않아 임대가 만료된 16틱에 다시 공고한다. 19틱에 C를 선정하고 20틱에 재결합해 22틱에 배송한다. D군도 임대 만료 후 기본 운송 행동이 가능하지만 새 배정을 발행하지 않는다.

## 정책과 정보 경계

| 군 | 정책 | 통신 |
|---|---|---|
| A·B | 보이는 동료와 자신의 화물까지 맨해튼 거리, 좌석 ID 순으로 주 운반자를 판단한다. | A는 무통신, B는 제한 방송 |
| C | 좌석 A는 주 운반자, B는 지원자, C는 탐색자다. | 제한 방송 |
| D | 최초 입찰로 역할을 선택한다. 배정 만료 후 기본 행동으로 돌아간다. | 제한 방송 |
| E·F | 공석에 대한 재공고를 허용한다. | E는 제한 방송, F는 판당 송신 건수만 무제한 |

- [각 정책](../../src/mas_sandbox/policies/cooperation.py)은 자신의 지형 기억·방문 횟수·수신함·본인 송신 승인만 사용한다. 전역 생존자 목록과 숨은 지도는 주지 않는다. 출구 발견과 화물 위치의 반복 방송을 억제한다. 직접 본 빈칸은 오래된 화물 제보보다 우선한다.
- 상위 목표는 탐색·집결·지원·보급·운반으로 나눈다. [이동 정책](../../src/mas_sandbox/policies/cooperation_motion.py)은 [기존 BFS](../../src/mas_sandbox/core/pathfinding.py)로 한 틱의 행동을 구한다. 정책 모듈의 기존 BFS 가져오기 경로를 유지했다. 시야 반경과 개인 기억은 판단 직전 입력에 포함한다. 프레임에서 입력과 선택한 목표·대상·역할·행동·송신 제안을 좌석별로 볼 수 있다.
- 연결된 두 명은 공통 시야에 들어오는 두 칸 대형의 경로만 사용한다. 출구가 바로 보이지 않으면 유효한 공유 출구 좌표를 방향 단서로 사용한다. 결합 중 같은 화물을 같은 칸에서 네 번 보면 연결을 해제한다. 입찰 대기 외에 WAIT 또는 미결합 LINK가 세 번 이어지면 탐색을 시도한다.
- [입찰](../../src/mas_sandbox/policies/cooperation_auction.py)은 요청자 ID와 공고 순번으로 중복을 정리한다. 공고 후 기본 3틱에 수신한 입찰 중 비용이 가장 낮은 지원자 한 명을 고른다. 동률이면 좌석 ID가 작은 쪽이 우선이다. 나머지는 탐색한다. 예산이 소진되거나 적합한 입찰이 없으면 기본 행동을 사용한다.
- [검증 비용](../../src/mas_sandbox/core/cooperation.py)은 개인이 아는 최단 경로 길이 + max(0, 30 − 잔여 에너지) + 기존 임무 또는 결합 시 10이다. 경로를 모르면 길이 대신 10,000 + 맨해튼 거리를 사용한다. 이 수치와 에너지 25 이하 보급 우선 기준은 개발용 초기값이다.
- 기본 임대는 송신 시점부터 10틱이다. 운반자는 결합 중 화물 위치 변화로 자신의 임대를 갱신한다. 다른 좌석의 실제 이탈 여부를 중앙에서 통지하지 않으므로 각자의 임대 만료 시점이 다를 수 있다. 송신 거부된 공고와 배정은 발신자 상태에서도 철회한다.

## 검증과 한계

```sh
uv run pytest -q tests/unit/test_cooperation_auction.py tests/unit/test_cooperation_motion.py tests/integration/test_cooperation_policies.py
```

고정 맵에서 이탈 없이 A~C는 5틱, D~F는 9틱에 배송했다. 정책 호출 순서를 뒤집어도 모든 틱의 관측·선택·통신·운송 결과가 같았다.

개발용 시드 42, 기본·개방·병목·방 지형, 정상 조건 24판에서 A는 0/4, B~F는 각각 1/4 성공했다. 나머지 19판은 운반 가능 인원 부족으로 끝났다. 같은 지형을 반복 비교한 점검이므로 통신이나 재배정 효과를 추정하지 않는다. 공통 시야 안에서만 경로를 정하면 복잡한 지형에서 순환할 수 있다. CO-05 리플레이로 탐색·집결·운반 단계별 실패를 확인하고 CO-06에서 개발 배치로 조정한다. 시드 42의 이 배치들은 최종 평가에서 제외한다.

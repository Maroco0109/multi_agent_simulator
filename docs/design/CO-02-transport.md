# CO-02 · 공동 운송과 배송 판정

[5차 계획](../FIFTH_ADVANCED_PLAN.md)의 두 번째 단계다. 기존 resource_race의 실행기와 체크섬은 유지한다. 협력 전이는 Python 함수와 테스트로 실행한다. 통신은 CO-03, 자율 정책은 CO-04, 시각화·재생은 CO-05에서 연결한다.

## 무통신 배송 재현

저장소 루트에서 아래 명령을 실행한다.

```sh
uv run python - <<'PY'
from pathlib import Path
from mas_sandbox.core.models import Direction
from mas_sandbox.core.transport import step
from mas_sandbox.scenarios.cooperation_maps import parse_world

spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text())
east = Direction.E
moves = [{"A": east}, {"A": "LINK", "B": "LINK"}] + [{"A": east, "B": east}] * 3
for commands in moves:
    state = step(spec, state, commands).state
    print(state.tick, state.cargo, state.pair, state.reason)
assert state.reason == "DELIVERED"
PY
```

[고정 맵](../../configs/maps/cooperation_01.txt)에서 A가 1틱에 화물 (2, 2)에 도착한다. 2틱에 남쪽의 B와 결합하고 3~5틱에 동쪽으로 세 칸 이동해 (5, 2)에서 배송한다. C는 대기한다. 이 예제는 미리 정한 행동으로 운송 규칙을 확인한다. 자율 협력 성능은 이후 별도 평가한다.

## 배치 검증

[맵 생성기](../../src/mas_sandbox/scenarios/cooperation_maps.py)의 `generate_world(config, seed, terrain, rejected_reasons=...)`는 기본·개방·병목·방 구조를 각각 default, open, bottleneck, rooms로 받는다. 설정은 [협력 TOML](../../configs/cooperation.toml)에서 읽는다. 외곽은 벽이고 가로·세로 최소 6칸이다. A·B·C는 시작점, $는 화물, E는 출구, S는 보급품, #은 벽, 마침표는 빈칸이다.

- 시작점마다 화물에 접근할 수 있어야 한다. 대형 탐색은 (주 운반자 위치, 지원자 위치) 쌍을 BFS로 확장한다. 두 칸 모두 통과할 수 있는 평행 이동과, 주 운반자를 고정한 채 지원자가 걸어서 다른 인접 칸에 도달해 재결합하는 경로를 허용한다.
- 검사는 정적 지형만 다룬다. 다른 에이전트의 점유, 에너지, 제한 시간, 실제 정책의 탐색 성공은 별도 조건이다. 이 검사용 전체 지도는 정책 입력에 포함하지 않는다.
- 재시도 시 전달한 목록에 START_UNREACHABLE 또는 FORMATION_UNREACHABLE을 순서대로 남긴다. 100회 실패하면 사유별 건수와 함께 중단한다. 실험 실행기는 평가 전 배치와 제외 사유를 확정해야 한다.

## 한 틱의 규칙

[전이 함수](../../src/mas_sandbox/core/transport.py)는 입력 상태를 수정하지 않는다. 후속 실행기는 예정 이탈 대상에 대해 관측 전에 `withdraw`를 호출한다. 생존자가 둘 미만이면 추가 행동 없이 종료한다.

1. 같은 화물에 대해 주 운반자와 상하좌우의 지원자가 동시에 LINK를 내면 결합한다. 후보가 여럿이면 시드·link·진행할 틱·지원자 ID로 파생한 값이 가장 작은 후보를 선택한다. 동점은 ID 순이다.
2. 연결된 두 명이 같은 방향을 내야 함께 한 칸 이동한다. 대형 내부의 기존 칸으로 이동할 수 있다. 외부 에이전트가 틱 시작 시 점유했던 칸, 벽, 경계 밖, 서로 경합하는 목적지는 차단한다. 목적지 경합 시 양쪽 모두 정지한다. 한쪽의 RELEASE만으로 해제되며 그 틱에는 대형이 움직이지 않는다.
3. 생략한 행동은 WAIT이다. COLLECT는 현재 칸의 보급품 하나를 소모해 상한까지 회복한다. 정지·충돌·결합·해제를 포함해 모든 생존자가 행동 비용을 낸다.
4. 배송은 에너지 소진보다 먼저 판정한다. 주 운반자가 출구에 도달하면 같은 틱에 둘 다 소진돼도 성공이다. 이후 인원 부족, 시간 만료 순으로 종료한다. 이탈·소진 시 점유를 없애고 화물은 마지막 주 운반자 위치에 한 개만 남긴다.

## 검증

```sh
uv run pytest -q tests/unit/test_transport.py tests/unit/test_cooperation_maps.py tests/integration/test_cooperation_delivery.py
```

네 지형의 개발 시드 0~14로 60판에서 임의 행동과 40틱 이탈을 검사한다. 점유 중복, 벽 진입, 결합 전 화물 이동, 대형 분리를 검출한다. 이 배치는 CO-07 최종 평가에서 제외한다.

# CO-03 · 제한 방송과 관측 격리

[5차 계획](../FIFTH_ADVANCED_PLAN.md)의 통신 검증 단계다. [협력 실행기](../../src/mas_sandbox/runner/cooperation.py)는 호출 한 번에 한 틱을 처리한다. 정책은 자신의 불변 `PolicyInput`만 받아 행동과 송신 제안을 함께 반환한다. 정책 인스턴스끼리 가변 기억을 공유하지 않는다.

## 한 틱 재현

저장소 루트에서 실행하면 A와 B가 발견한 화물을 시야 밖의 C가 언제 알게 되는지 확인할 수 있다.

```sh
uv run python - <<'PY'
from pathlib import Path
from mas_sandbox.core.communication import Proposal, RadioState
from mas_sandbox.runner.cooperation import CooperationDecision, advance
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.scenarios.cooperation_maps import parse_world

def discover(view):
    if view.cargo is None:
        return CooperationDecision()
    message = Proposal(view.agent_id, view.tick, "DISCOVERY", view.tick, view.cargo)
    return CooperationDecision(messages=(message,))

spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text())
limits = load_cooperation_config(Path("configs/cooperation.toml")).radio_limits()
radio = RadioState()
for _ in range(2):
    frame = advance(spec, state, radio, dict.fromkeys("ABC", discover), limits)
    state, radio = frame.state, frame.radio
    view = frame.views["C"]
    print(state.tick, view.cargo, len(view.inbox), len(view.board), radio.received_count)
PY
```

| 틱 | C가 직접 본 화물 | C의 유효 수신함 | C의 정보판 | 전체 누적 수신 |
|---|---|---|---|---|
| 1 | 없음 | 0 | 0 | 0 |
| 2 | 없음 | 2 | 1 | 4 |

## 전달 규칙

1. [운송 상태](../../src/mas_sandbox/core/transport.py)에 예정 이탈을 먼저 적용한다. 종료하지 않았다면 직전 틱에 승인한 제안을 현재 생존자 중 발신자를 제외한 동료에게 전달한다. 발신자가 송신 후 이탈해도 이미 보낸 메시지는 전달한다. 정책은 중앙의 생존자 목록을 받지 않는다.
2. 모든 에이전트의 맨해튼 반경 관측과 개인 수신함을 확정한 뒤 정책을 호출한다. [정보판](../../src/mas_sandbox/core/cooperation.py)은 유효 수신함에서만 계산한다. 발견은 화물과 출구별로, 역할 메시지는 종류와 발신자별로 가장 최근 관측을 선택한다. 동률은 발신자 ID 오름차순, 순번 내림차순이다.
3. [통신 처리기](../../src/mas_sandbox/core/communication.py)는 실제 호출 좌석과 발신자를 대조한다. 발신자 ID 순으로 처리하고 각 발신자가 제출한 순서를 유지한다. 승인 순번은 0 이상 2⁶³ 미만의 정수이며 직전 승인 순번보다 커야 한다. 거부된 제안은 한도와 순번을 소모하지 않는다.
4. 승인 후 운송 전이를 실행한다. 확정한 송신 수와 바이트는 종료 틱에도 집계한다. 다음 틱이 없으면 수신 수는 늘지 않는다. 마지막 결과의 대기열을 다음 판에 재사용하지 않는다.

### 검증하는 정보

| 종류 | 허용 조건 |
|---|---|
| DISCOVERY | 현재 직접 보이는 화물 또는 출구 좌표. 대상 종류는 실행기가 정한다. |
| REQUEST | 현재 보이는 화물 좌표 |
| BID | 유효 요청의 화물 좌표와 [CO-04에서 갱신한 경로·에너지·임무 비용](CO-04-policies.md). 같은 좌표의 요청이 여럿이면 정보판의 발신자 순으로 선택한다. |
| ASSIGN | 본인이 요청하고 유효한 입찰을 받은 에이전트 ID. 요청자와 요청 순번을 입찰에서 이어받는다. |
| RELEASE | 결합 상대 또는 배정이 있는 발신자 본인의 ID |

기본 설정은 에이전트마다 틱당 1건, 판당 20건, 건당 256바이트다. 수신 틱을 제외한 정규화 JSON의 UTF-8 바이트를 센다. 관측 틱 t의 메시지는 t+1부터 t+9까지 보이며 t+10에 제거한다. 무통신은 `radio_limits(enabled=False)`, 판당 한도 해제는 `radio_limits(unlimited=True)`로 판 시작 시 선택해 고정한다.

`rejections`에는 현재 틱의 실제 발신 좌석·순번·거부 사유가 남는다. 무통신(DISABLED), 위조(FORGED), 형식(INVALID), 순번 재사용(DUPLICATE), 수신 전 만료(EXPIRED), 근거 부족(UNVERIFIED), 틱·판 한도(TICK_LIMIT, EPISODE_LIMIT), 크기 초과(TOO_LARGE)를 구분한다.

## 검증과 범위

```sh
uv run pytest -q tests/unit/test_communication.py tests/integration/test_cooperation_communication.py
```

고정 배송 행동으로 6개 호출 순서와 통신 유무를 교차 검증한다. 개발 맵 4종 × 시드 0~14에서 25틱 동안 정지한 채 보이는 화물 또는 출구를 매 틱 방송한 별도 점검에서는 460건 승인, 920건 수신, 115건 거부를 확인했다. 정순과 역순의 결과는 일치했다. 이 점검은 전달 규칙을 검증하며 협력 성공률은 측정하지 않는다.

CO-04에서 개인 기억, 경로·에너지 기반 입찰 비용, 재배정 규칙을 연결했다. 현재 실행기는 정책 예외를 호출자에게 전달한다. 틱별 영구 기록과 화면은 CO-05 범위다.

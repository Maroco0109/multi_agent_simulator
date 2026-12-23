# CO-05 · 협력 기록과 Pygame 재생

[5차 계획](../FIFTH_ADVANCED_PLAN.md)의 협력 정책을 한 판 실행하고 저장한 뒤, 정책 호출 없이 같은 통신과 운송 결과를 재현한다. 아래 명령은 저장소 루트 기준이다.

## 실행과 화면 조작

```sh
uv sync --locked --extra viewer
uv run python -m mas_sandbox cooperate --group E --seed 42 --depart B --at 7 --out runs/recovery --view
uv run python -m mas_sandbox replay runs/recovery
uv run python -m mas_sandbox replay runs/recovery --view
```

첫 명령으로 실행 환경을 준비한 뒤 두 번째 명령으로 새 판을 저장·검증하고 화면을 연다. 같은 경로를 덮어쓰지 않는다. 이미 저장한 판은 마지막 두 명령으로 검증하거나 다시 본다. 화면은 첫 틱에 일시 정지한 상태로 열린다.

| 키 | 동작 |
|---|---|
| Space | 재생 또는 일시 정지 |
| ← / → | 이전·다음 틱으로 이동 후 정지 |
| Home / End | 첫 틱·마지막 틱 |
| 0 | 전체 지도와 행동 후 상태, 선택한 역할·목표·행동, 승인한 송신, 이탈·충돌·소진 표시 |
| 1 / 2 / 3 | A / B / C의 판단 직전 관측과 개인 기억, 해당 좌석의 결정과 유효 수신함만 표시 |
| Esc | 창 닫기 |

노란 테두리는 화물, 노란 연결선은 운반 대형, 녹색 칸은 출구, 청록색 점은 보급품이다. 개인 화면의 어두운 칸은 전에 본 지형이다. 현재 보이지 않는 동료·화물과 다른 정책의 제안은 표시하지 않는다. 수신함은 최신 7건과 전체 유효 건수를 표시한다. 이탈한 좌석은 이후 관측이 없으므로 화면에 지도를 남기지 않는다.

## 두 가지 개발 사례

- **재배정 성공** — 위 고정 맵에서 7틱에 B가 이탈한다. 19틱에 A가 C에게 배정 메시지를 보내고 20틱에 C가 받아 결합한다. 22틱에 배송한다. 19틱과 20틱을 전체·C 화면에서 비교하면 송신과 수신의 차이를 볼 수 있다.
- **운반 인원 부족** — 아래 방 구조 맵에서는 행동 후 기준 68틱에 운반 대형이 있었지만 화물이 차지한 좌표는 4개였다. 100틱에 B가 소진되고 120틱에 A와 C가 소진된다. 이 한 판에서 반복 이동이 관찰됐다. CO-06에서는 배치별로 막힌 이동, 대형 해제, 같은 좌표 재방문을 나눠 확인한다.

```sh
uv run python -m mas_sandbox cooperate --group A --terrain rooms --seed 42 --out runs/rooms-a42 --view
```

`--terrain`은 fixed(기본 고정 맵), default, open, bottleneck, rooms를 지원한다. 생성 맵은 [협력 설정](../../configs/cooperation.toml)을 사용한다. fixed는 [고정 맵](../../configs/maps/cooperation_01.txt)과 파서의 기본 물리 규칙을 사용한다. `--group`은 [A~F 비교군](CO-04-policies.md) 중 하나이며 기본값은 E다. 이탈은 `--depart`로 지정한 경우에만 적용한다. `--at` 생략 시 40틱이다.

시드 42에서 네 가지 생성 지형과 여섯 실험군을 조합한 정상 조건 24판을 확인했다. 기록 없이 실행한 결과, 기록 시점의 프레임, 정책 없이 재생한 프레임이 총 2,500틱에서 일치했다. 이 비교에는 개별 관측·기억, 결정, 통신 대기열과 물리 상태가 포함된다.

## 파일과 검증 범위

| 파일 | 담는 내용 |
|---|---|
| cooperation.json | `cooperation.run.v1`, 초기 지도와 상태, 규칙, 설정, 시드, 실험군, 예정 이탈 |
| events.jsonl | 틱별 실제 이탈, 개인 관측과 수신 참조, 역할·목표·대상·행동·송신 제안, 승인·거부, 행동 결과와 상태·통신 체크섬 |
| summary.json | 종료 사유, 완료 틱, 송신 수·수신 수·바이트, 마지막 누적 체크섬 |

[기록기](../../src/mas_sandbox/telemetry/recorder.py)는 매 틱 좌석별 판단 한 건을 기록한다. 각 좌석의 `outcome.key`는 초기 설정에서 계산한 실행 ID, 판 ID, 틱, 좌석, 순번으로 같은 행의 관측과 결정을 식별한다. 동일 입력으로 반복 실행하면 같은 ID가 나온다. 재시도별 경로는 별도로 관리한다. 메시지는 발신자와 순번으로 연결한다. 누적 지형 기억과 수신함 본문은 매 틱 복제하지 않는다. 관측의 memory와 inbox 자리는 비우고 이전 관측 및 송신 기록에서 복원한다. 학습에 사용할 때는 [재생기](../../src/mas_sandbox/telemetry/replay.py)가 반환하는 프레임의 views를 사용한다.

재생기는 초기 상태에서 이탈·관측·전달·운송을 다시 계산하고 [틱 기록](../../src/mas_sandbox/telemetry/cooperation_log.py)과 누적 체크섬을 비교한다. 정책 자체가 왜 특정 역할을 골랐는지는 재판단하지 않는다. 역할과 제안의 사후 편집은 체크섬으로 감지한다. 체크섬을 전부 다시 작성한 기록의 진본 여부까지 증명하지 않는다. 시각·실행 경로는 체크섬에서 제외한다.

기존 resource_race 기록은 기존 읽기 경로를 유지한다. 협력 기록은 완료된 판만 지원하며 화면을 열기 전에 검증한다. 검증 일치는 종료 코드 0, 결과 불일치는 1, 지원하지 않는 버전이나 형식 오류는 2다.

```sh
uv run pytest -q tests/integration/test_cooperation_replay.py tests/unit/test_cooperation_viewer.py
```

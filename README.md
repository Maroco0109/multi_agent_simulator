# Multi-Agent Simulation Sandbox

제한된 자원·부분 관측·시간 제약이 있는 2D 격자에서 여러 자율 Agent가 독립적으로 판단하게 하고, 그 결과를 재현 가능하게 기록·비교하는 AI 의사결정 실험용 샌드박스. **현재 F01(도메인 모델과 결정론 키트)까지 구현했다. 행동·충돌·관측·Tick 엔진은 F02~F05에서 들어간다.**

## 문제

규칙 기반, 계획 기반, LLM, 강화학습 Agent를 "같은 조건"에서 비교하려면 환경이 결정론적이어야 하고, 각 Agent가 자기 시야 밖 정보를 얻지 못해야 하며, 모든 실행을 다시 검증할 수 있어야 한다. 게임 엔진을 그대로 쓰면 이 세 조건을 통제하기 어렵다. 이 프로젝트는 게임과 비슷한 환경을 직접 만들어 실험 장치로 쓰는 것이 목적이다.

## 접근 (계획)

- 시뮬레이션 코어는 UI·네트워크·LLM·DB 없이 표준 라이브러리만으로 동작하는 순수 상태 전이로 만든다.
- 모든 Agent는 같은 Tick 시작 스냅샷에서 자기 시야만 담은 불변 관측을 받고, 행동은 엔진이 동시에 검증·충돌 해소한다.
- 시드 파생과 난수를 직접 구현하고 Tick마다 상태 체크섬을 남겨, 기록만으로 엔진을 다시 돌려 검증하는 리플레이를 지원한다.
- Headless 실행과 반복 실험(시드 × 정책 배치 × 좌석 교대)을 먼저 만들고, Pygame Viewer는 관찰 도구로 나중에 붙인다.
- 패키지 관리는 uv, 코드는 src 레이아웃(`src/mas_sandbox`)이다. pytest·Ruff·mypy(strict) 설정은 `pyproject.toml` 한곳에 두고, 의존성은 `uv.lock`으로 고정한다.

설계 문서: [docs/PLAN.md](docs/PLAN.md)(명세와 기능 목록), [docs/design/](docs/design/)(기능별 설계, 세부 결정, 계획 검토 결과).

## 결과

지금 있는 것:

- F00 부트스트랩: 패키지 골격, CLI(`--help`, `--version`), pytest·Ruff·mypy 설정.
- F01 시뮬레이션 코어의 바탕(`src/mas_sandbox/core/`, 표준 라이브러리만 사용):
  - `models.py`: 불변 상태 모델(`Position`, `Direction`, `GridMap`, `Rules`, `WorldSpec`, `WorldState` 등). 만들 때 Agent를 id 순, 자원을 `(y, x)` 순으로 정렬해 입력 순서가 결과에 닿지 않는다.
  - `rng.py`: `derive_seed`(blake2b 기반 시드 파생)와 `DeterministicRng`(blake2b 카운터, 거절 샘플링). 표준 `random`과 달리 Python 버전이 달라도 같은 수열이 나온다.
  - `canonical.py`: 정규화 JSON과 SHA-256 상태 체크섬. float을 거부하고 Enum은 이름, 좌표는 list로 쓴다.

CLI의 `run`·`replay`·`experiment` 명령은 실제 동작과 함께 F07·F10·F09에서 추가한다. 기능별 진행 상황은 [docs/PROGRESS.md](docs/PROGRESS.md)에 기록한다.

### 설치

필요한 것: Python 3.12 이상, [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Maroco0109/multi_agent_simulator.git
cd multi_agent_simulator
uv sync
```

`uv sync`는 `.venv`를 만들고 `uv.lock`에 고정된 개발 의존성(pytest, Ruff, mypy)까지 설치한다. 특정 인터프리터를 쓰려면 경로를 지정한다.

```bash
uv sync --python /path/to/python3.12
```

### 실행

```bash
uv run python -m mas_sandbox --help
uv run python -m mas_sandbox --version
```

```text
$ uv run python -m mas_sandbox --help
usage: mas_sandbox [-h] [--version]

결정론적 멀티 에이전트 시뮬레이션 실험 샌드박스

options:
  -h, --help  show this help message and exit
  --version   버전을 출력하고 종료한다
```

종료 코드는 `0` 성공, `1` 실행 중 실패, `2` 사용법·입력·설정 오류다.

### 테스트와 정적 분석

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run mypy src
```

확인한 결과(2026-12-15, macOS, Python 3.12.14, uv 0.13.15): pytest 74 passed, Ruff·mypy(strict) 오류 없음. 같은 lock을 Python 3.14.7 임시 환경에 설치해도 74 passed였다. 시드 파생·난수·체크섬의 골든 값이 두 버전에서 같다는 뜻이다. F00 시점에 저장소를 새 폴더에 clone해 위 설치 명령과 `uv run pytest`만으로 통과하는 것도 확인했다.

## 배운 점·한계

설계 검토에서 확인한 주요 위험: 명세의 모호한 규칙이 많으면 같은 "결정론적 엔진"도 구현마다 결과가 달라진다는 점, 문자열·Enum 해시 때문에 집합 순회 순서가 프로세스마다 바뀌는 점, 고정 맵에서는 정책이 탈출구 위치를 외울 수 있다는 점. 자세한 내용은 [docs/design/REVIEW.md](docs/design/REVIEW.md).

F01에서 배운 점: "다른 `PYTHONHASHSEED`에서 결과가 같은가"를 확인하는 테스트도 빈 통과가 될 수 있다. 처음 Agent 3명짜리 `set`은 시드 0과 12345에서 순회 순서가 우연히 같아서, 코어의 정렬을 지워도 테스트가 통과했다. 지금은 입력 순서가 실제로 달랐는지도 단언하고, 정렬을 지운 변형 코드로 테스트가 실패하는 것을 확인했다.

## 관련 기술

Python 3.12, 멀티 에이전트 시뮬레이션, 결정론적 시뮬레이션·재현성, 부분 관측(POMDP), 이벤트 소싱·리플레이, 실험 설계(쌍 비교), pytest·mypy·Ruff, uv, Pygame(예정), LLM Agent·강화학습(예정)

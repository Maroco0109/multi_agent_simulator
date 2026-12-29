# PROGRESS

기능마다 한 덩어리씩 덧붙인다: 날짜, 기능 이름, PR·이슈 링크, 바뀐 구조나 내린 결정과 이유, 실행 명령과 결과, 알려진 문제, 다음 후보.

## 2026-12-15 F00 프로젝트 부트스트랩

이슈 #1 · PR #17 · 브랜치 `feature/02_bootstrap` · 설계 `docs/design/F00-bootstrap.md`, DD-27

### 환경

- `/opt/homebrew/bin/python3.12 --version` → `Python 3.12.14`
- `uv --version` → `uv 0.13.15 (Homebrew 2026-12-12 aarch64-apple-darwin)`
- 참고: PATH의 `python3 --version` → `Python 3.14.7`

### 바뀐 구조

- `pyproject.toml`(배포 이름 `mas-sandbox`, 패키지 `mas_sandbox`, `requires-python = ">=3.12"`, 빌드 백엔드 `uv_build`), `uv.lock`
- `src/mas_sandbox/`: `__init__.py`(`__version__ = "0.1.0"`), `__main__.py`, `cli.py`, `py.typed`
- `tests/unit/test_cli.py`(T-F00-01~03, 인자 없음, 버전 일관성), `tests/integration/test_entrypoint.py`(T-F00-04, 종료 코드 2 전달)

### 결정과 이유

- uv 확보: DD-27 기본안. `/opt/homebrew/bin/uv`(Homebrew)가 이미 있어 그대로 썼다. `.tools/` 대체안은 쓰지 않았다.
- Python 지정과 다운로드 차단(DD-27): 모든 uv 명령을 `UV_PYTHON_DOWNLOADS=never`를 설정한 셸에서 실행했다. `.venv`를 처음 만든 명령(`uv add --dev ...`)에 `--python /opt/homebrew/bin/python3.12`를 붙였고, 이후 `uv sync`·`uv run`은 그 `.venv`(3.12.14)를 다시 썼다. 다운로드 차단은 `pyproject.toml`에 넣지 않았다.
- `.python-version`은 만들지 않았다(`uv init --no-pin-python`, pyenv 충돌).
- `uv init`에 설계의 옵션 외에 `--no-readme --vcs none --author-from none`을 붙였다. 기존 README와 git 저장소를 건드리지 않고, git 설정의 이메일이 `pyproject.toml`의 `authors`로 들어가지 않게 하려는 것이다. 실행 뒤 `git status`로 README·`.gitignore`가 그대로인 것을 확인했다.
- `uv init`이 만든 콘솔 스크립트(`[project.scripts] mas-sandbox`)는 지웠다. 진입점은 설계대로 `python -m mas_sandbox` 하나만 둔다.
- `__version__`은 `__init__.py`의 문자열이고, 설치 메타데이터(`pyproject.toml`의 version)와 같은지 테스트로 검사한다. `uv_build`는 동적 version을 쓰지 않는 쪽이 단순해서다.
- 인자 없이 실행하면 도움말을 출력하고 0을 돌려준다. 하위 명령이 생기는 F07에서 다시 정한다.
- pytest는 9.0부터 지원하는 `[tool.pytest]` 네이티브 TOML 표에 설정했다. `strict = true`, `--import-mode=importlib`(테스트 폴더에 `__init__.py` 없이도 파일 이름이 겹쳐도 되게).
- Ruff `extend-exclude = ["*.md"]`: Ruff 0.17은 Markdown 안의 Python 코드 블록도 포맷해서, 처음 실행했을 때 설계 문서 12개가 `ruff format --check`에 걸렸다. 설계 문서의 시그니처 초안은 한 줄에 필드를 몰아 적은 요약이라 포맷 대상에서 뺐다.
- `py.typed`를 넣었다. 패키지 밖 코드(예: `mypy --strict tests`)가 `mas_sandbox`의 타입을 읽게 하려는 것이다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`)

```text
uv init --package --name mas-sandbox --no-pin-python --python /opt/homebrew/bin/python3.12 \
  --no-readme --vcs none --author-from none --description "..."
uv add --dev pytest ruff mypy --python /opt/homebrew/bin/python3.12
uv run python --version          → Python 3.12.14
uv run pytest                    → 7 passed
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 5 files already formatted
uv run mypy src                  → Success: no issues found in 3 source files
uv run mypy --strict tests       → Success: no issues found in 2 source files (설계 범위 밖 추가 확인)
uv run python -m mas_sandbox --help      → 종료 코드 0
uv run python -m mas_sandbox --version   → 0.1.0
uv run python -m mas_sandbox --bogus     → 종료 코드 2, stderr에 "unrecognized arguments: --bogus"
```

설치된 버전: pytest 9.2.0, ruff 0.17.7, mypy 2.4.1.

### T-F00-05 (새 폴더 clone)

임시 폴더에 GitHub에서 `feature/02_bootstrap`을 clone하고, uv 캐시도 빈 폴더(`UV_CACHE_DIR`)로 바꿔 패키지를 네트워크에서 새로 받게 했다.

- A(이 Mac 기준, DD-27): `uv sync --python /opt/homebrew/bin/python3.12` → `uv run python --version` `Python 3.12.14`, `uv run pytest` 7 passed, Ruff·mypy 통과, `git status` 깨끗함(`uv.lock` 변경 없음), `.python-version` 없음.
- B(README 기본 명령 그대로): `uv sync` → PATH의 3.14.7이 잡혔고 `uv run pytest` 7 passed, `git status` 깨끗함.

### 알려진 문제

- `--python` 없이 `uv sync`를 하면 이 Mac에서는 3.14.7로 `.venv`가 만들어진다(B). 테스트는 통과하지만 DD-27의 개발 인터프리터는 3.12이므로, 이 Mac에서는 첫 `uv sync`에 `--python /opt/homebrew/bin/python3.12`를 붙인다.
- DD-27 옵션을 확정한 계획 보완 PR #16은 머지되지 않고 닫혔지만, 그 커밋(89747c7)을 PR #17에 cherry-pick해서 develop의 `DECISIONS.md` DD-27과 `F00-bootstrap.md`에는 보완이 들어가 있다. (2026-12-15 F01 PR에서 정정: 처음에는 "develop에 보완이 없다"고 잘못 적었다.)

### 다음 후보

- F01 도메인 모델과 결정론 키트 (#2). F00이 develop에 머지되면 시작할 수 있다.

## 2026-12-15 F01 도메인 모델과 결정론 키트

이슈 #2 · PR #19 · 브랜치 `feature/03_core-model` · 설계 `docs/design/F01-core-model.md`, DD-01·02·11~15·18

### 바뀐 구조

- `src/mas_sandbox/core/`: `__init__.py`, `models.py`(Enum, `Position`, `Resource`, `AgentState`, `GridMap`, `Rules`, `WorldSpec`, `WorldState`), `rng.py`(`derive_seed`, `DeterministicRng`), `canonical.py`(`canonical_json`, `sha256_hex`, `static_hash`, `state_to_canonical`, `state_checksum`). `models.py`에는 칸 정렬 키 `yx_key`도 있다.
- 테스트: `tests/unit/test_core_models.py`(T-F01-01·02), `test_rng.py`(T-F01-03·04), `test_canonical.py`(T-F01-05), `test_core_imports.py`(T-F01-07), `tests/integration/test_core_determinism.py`(T-F01-06)

### 결정과 이유

- 정렬·복사·검증을 `create()`가 아니라 `__post_init__`에 두었다. 생성자를 직접 부르거나 `dataclasses.replace()`를 써도 Agent id 순, 자원 `(y, x)` 순, 읽기 전용 매핑이 보장된다. `create()`는 Iterable을 받아 생성자로 넘기기만 한다.
- `WorldState`는 음수 tick, 중복 agent_id, 수량 1 미만 자원을 `ValueError`로 거부한다. 다 쓴 스택은 상태에서 지운다는 DD-13·DD-15 규칙을 생성 시점에 강제한 것이다.
- `GridMap`은 tiles를 tuple로 복사하고 모양(`height`행 × `width`열)과 타입을 검사한다. `tile_at()`은 맵 밖이면 `IndexError`다. 음수 좌표가 Python 음수 인덱스로 반대편 칸을 읽는 것을 막는다.
- `WorldSpec.agent_ids`는 정렬해 두고 중복이면 `ValueError`다(DD-14).
- `Direction` 값은 `(dx, dy)` tuple이고 `dx`·`dy` 속성을 둔다. 정의 순서가 `N, E, S, W`(DD-01)다.
- `derive_seed` 인코딩: `b"mas-sandbox/seed/v1"` + 값마다 타입 태그(`i`/`s`) + 4바이트 길이 + 내용(정수는 부호 있는 big-endian 최소 바이트, 문자열은 UTF-8)을 blake2b(8바이트)로 해시하고 상위 63비트를 쓴다. root와 `DeterministicRng` seed는 0 이상 2^63 미만만 받고 `bool`은 거부한다(`True`가 `1`과 같은 시드가 되지 않게).
- `DeterministicRng`: `b"mas-sandbox/rng/v1"` + seed 인코딩 + 8바이트 카운터를 blake2b(8바이트)로 해시한 64비트 정수열. `randbelow`는 `2^64 - 2^64 % n` 미만만 받는 거절 샘플링이다. `shuffle`은 Fisher-Yates로 새 list를 돌려준다.
- `canonical_json`: Enum을 int·str보다 먼저 검사한다(IntEnum·StrEnum이 값으로 새지 않게). dict 키는 str만 받는다(정수 키 `1`과 `"1"`이 JSON에서 같아지는 것을 막음). `allow_nan=False`도 켰다.
- `static_hash`는 DD-13대로 격자(width, height, 타일 이름 2차원 list), 규칙(모든 필드), `collision_seed`만 넣는다. agent_ids는 매 Tick 상태의 agents 목록에 들어가므로 넣지 않았다.
- `state_to_canonical`은 이미 JSON 값(list, 문자열)만 담아 JSON 왕복 뒤에도 같은 dict가 된다. F08·F10은 기록된 `state`로 `sha256_hex(canonical_json(state))`를 다시 계산하면 된다.
- 골든 값 고정: `derive_seed` 3개(T-F01-03), `DeterministicRng(7)` 수열 5개, 표본 상태의 `static_hash`·`state_checksum`. 인코딩이나 DD-13 형식이 바뀌면 이 테스트가 실패한다.
- 칸 정렬 키 `yx_key(position)`을 `models.py`에 공개 함수로 두었다. `Position`은 tuple이라 그냥 `sorted()`하면 `(x, y)` 순이 되어, F02 후보 칸 정렬(DD-15)·F04 관측 목록·F06 동점 처리에서 조용히 DD-14와 다른 순서가 될 수 있다. 칸을 정렬하는 곳은 `key=yx_key`를 쓴다.
- `WorldSpec`은 `collision_seed`가 0 이상 2^63 미만 int인지, `agent_ids`가 str의 tuple인지 생성 시점에 확인한다. 손상된 기록에서 만든 spec이 Tick 1의 `derive_seed`에서야 실패하거나, 문자열 하나가 글자 단위 id로 쪼개지는 것을 막는다.
- `WorldState.__reduce__`를 두어 pickle과 `copy.deepcopy()`가 된다(`MappingProxyType`은 둘 다 안 된다). `dataclasses.asdict()`와 `hash()`는 여전히 안 되므로 기록은 `state_to_canonical()`로 한다.
- 위 세 가지와 거절 샘플링 경로 테스트(`n = 2^63 + 1`, 골든 값), T-F01-06의 `agent_ids` 비교, T-F01-07의 하위 패키지 검사(`rglob`)는 독립 코드 리뷰(code-reviewer 에이전트, 차단 0·중간 3·낮음 5)의 지적을 반영한 것이다. 반영하지 않은 지적: 상태 int 필드에 `bool`이 들어오면 체크섬이 `true`로 달라지는 점(정상 경로에서 bool이 생기지 않아 검증 비용 대비 이득이 작음), `AgentState`에 plain tuple 좌표를 넣으면 체크섬 계산 때에야 실패하는 점(mypy가 막음).
- T-F01-06은 하위 프로세스에서 Agent 4명과 자원 6개를 일부러 `set`으로 거쳐 넘긴다. 처음 3명짜리 set은 `PYTHONHASHSEED` 0과 12345에서 순회 순서가 우연히 같아서, 코어가 정렬을 빼도 통과하는 빈 테스트였다. 그래서 두 프로세스의 입력 순서가 실제로 다른지도 단언한다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run python --version          → Python 3.12.14
uv run pytest                    → 74 passed (F01 테스트 파일 5개만 돌리면 67 passed)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 14 files already formatted
uv run mypy src                  → Success: no issues found in 7 source files
uv run mypy --strict tests       → Success: no issues found in 7 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 74 passed (골든 값 포함), uv.lock 변경 없음
```

### 알려진 문제

- `WorldState`는 `MappingProxyType`을 담고 있어 `hash(state)`와 `dataclasses.asdict(state)`(그리고 `WorldState`를 담은 dataclass의 `asdict`)가 `TypeError`다. 상태를 set 원소나 dict 키로 쓰지 않고(필요하면 `state_checksum`을 키로), 직렬화는 `state_to_canonical()`로 한다.
- `Rules` 값 범위, Agent 위치 겹침, 시작 칸 통과 가능 여부는 검사하지 않는다. 설정 검증은 F02(DD-19), 상태 불변식은 F05(T-F05-12) 몫이다.
- `DECISIONS.md` DD-27은 머리말이 아직 "확인 필요"이고, 첫 줄에 "uv가 어디에도 없음"이라는 F00 이전 확인 상태가 남아 있다. F00에서 Homebrew uv를 썼으므로 상태를 고칠지는 REVIEW.md 사용자 결정 1과 함께 정한다.

### 다음 후보

- F02 시나리오 설정과 월드 생성 (#3)과 F03 행동 검증과 충돌 해소 (#4)는 둘 다 F01에만 의존한다. F01이 develop에 머지되면 번호가 앞선 F02부터 시작할 수 있다.

## 2026-12-15 F02 시나리오 설정과 월드 생성

이슈 #3 · PR #21 · 브랜치 `feature/04_scenario-world` · 설계 `docs/design/F02-scenario-world.md`, DD-12·14·15·16·17·19

### 바뀐 구조

- `src/mas_sandbox/scenarios/`: `maps.py`(`MapError`, `ParsedMap`, `parse_map`, `parse_map_bytes`, `read_map`, `distances_from`, `resource_candidates`, `validate_map`), `config.py`(`ConfigError`, `ScoreWeights`, `ScenarioConfig`, `load_scenario_config`, `KNOWN_KEYS`), `resource_race.py`(`agent_id_for`, `generate_world`, `score`)
- `configs/resource_race.toml`(코드 기본값과 같은 값을 모든 키에 적음), `configs/maps/resource_race_01.txt`(설계 문서의 초안 맵 그대로)
- 테스트: `tests/unit/test_maps.py`(T-F02-01~04), `test_scenario_config.py`(T-F02-05), `test_resource_race.py`(T-F02-06·07), `tests/integration/test_world_determinism.py`(`PYTHONHASHSEED` 0·12345에서 시드 1000~1009의 초기 상태 체크섬 비교)
- PLAN §13 Phase 1 "고정 맵 및 시드 기반 초기 자원 배치"를 체크했다.

### 결정과 이유

- `ParsedMap`에 `seats`(좌석 번호)를 더했다. 설계 초안의 `starts`만으로는 "시작 표식 2 누락" 같은 맵을 표현할 수 없다(T-F02-03). 좌석 번호가 이어지는지는 `validate_map()`이 Agent 수와 함께 본다.
- 탈출구 후보·시작점 칸은 `ParsedMap.grid`에서 EMPTY이고, `generate_world()`가 고른 탈출구만 EXIT로 바꾼 격자를 `WorldSpec`에 넣는다(DD-17).
- 연결 검사는 쓰는 좌석(`1..agents`)과 모든 탈출구 후보만 본다. 자원 후보에서는 쓰지 않는 좌석까지 모든 시작 표식과 모든 탈출구 후보를 뺀다. 그래서 `scenario.agents`를 바꿔도 같은 시드의 자원 배치와 탈출구가 같다(테스트 있음).
- 시드 파생은 DD-12 그대로: 탈출구 `derive_seed(root, "world", "exit")`, 자원 `derive_seed(root, "world", "resources")`, `collision_seed = derive_seed(root, "collision")`. 후보는 `(y, x)`로 정렬한 뒤 `DeterministicRng.shuffle`로 섞고 앞에서 가져간다(SUPPLY 먼저, LOOT 다음). 시드 42의 탈출구 `(0, 10)`, `static_hash`, 초기 `state_checksum`을 골든 값으로 고정했다.
- 설정은 점 경로 키로 다룬다. 기본값 < 파일 < 덮어쓰기. 덮어쓰기는 점 경로 키와 중첩 표를 모두 받는다(F09 실험 TOML에서 따옴표 없이 `scenario.max_ticks = 30`을 쓰면 중첩 표가 된다). 같은 키가 두 형태로 두 번 오면 오류, 아는 절의 빈 표(`[energy]`)는 허용, 철자가 틀린 빈 표(`[energyy]`)는 알 수 없는 키 오류다.
- 정수 설정에 `bool`·`float`·문자열이 오면 타입 오류다(`true`가 1로 통과하지 않게). 범위 오류 메시지는 `키 = 값: 허용 범위 a~b`이고, 위쪽 한계가 다른 값이나 맵에서 정해지면 괄호로 이유를 붙인다(예: `scenario.agents = 4: 허용 범위 1~3 (맵 maps/resource_race_01.txt의 시작 표식 3개)`).
- `load_scenario_config()`가 맵 파일을 한 번 읽어 `ScenarioConfig.parsed_map`과 `map_sha256`(원본 바이트의 SHA-256)으로 들고 있고, `generate_world(config, root_seed)`는 파일을 다시 읽지 않는다. 설계 초안의 `generate_world(config, parsed, seed)`에서 바꿨다. 실험 도중 맵 파일이 바뀌어도 같은 설정의 에피소드가 같은 격자를 쓰고, F08 manifest의 `map_sha256`이 실제로 쓴 격자의 해시가 되며, 다른 맵을 잘못 넘길 길이 없어진다. 맵 오류도 `ConfigError`로 바꿔 내므로 F07 CLI는 설정 로드에서 `ConfigError`만 잡으면 된다. F02·F07·F08 설계 문서의 해당 문장을 같이 고쳤다.
- `scenario.map`은 설정 파일 기준 상대 경로만 받는다. 절대 경로가 `to_dict()`로 manifest에 들어가면 다른 컴퓨터에서 뜻이 달라진다.
- 맵 줄은 `"\n"`으로만 나누고 줄 끝 `"\r"` 하나를 지운다. `str.splitlines()`는 `\f`·`\v`·`\x85`·` ` 등에서도 줄을 나눠 허용하지 않는 문자를 조용히 통과시킨다. 맵·설정 파일 모두 UTF-8 BOM을 허용한다.
- `ParsedMap`은 탈출구 후보가 `(y, x)` 순인지 생성 시점에 확인한다. 월드 생성이 그 순서대로 섞으므로, 직접 만든 맵의 순서가 다르면 같은 시드에서 다른 탈출구가 나온다.
- 독립 코드 리뷰(code-reviewer 에이전트, 차단 0·중간 1·낮음 9) 결과를 반영했다. 중간: 맵을 두 번 읽던 구조(위 `parsed_map`·`map_sha256`). 낮음: 제어 문자 줄 나눔, 탈출구 후보 순서 검사, 중복 키, 위쪽 한계가 0일 때 "허용 범위 1~0" 메시지(→ "허용 범위 없음"), 연결 오류가 엉뚱한 좌석을 탓하던 문구(→ "좌석 1의 시작점 …과 좌석 N의 시작점 …이 이어져 있지 않다"), 첫 줄 빈 줄 메시지, 절대 맵 경로·TOML BOM·철자 틀린 빈 표, `to_dict()`와 키 표의 일치 테스트. `PYTHONHASHSEED` 테스트는 문자열·Enum 집합 순회 회귀만 잡고 좌표 집합 순회는 못 잡는다는 지적은 테스트 docstring에 한계로 적었다(좌표 쪽은 골든 값과 Python 3.14 교차 실행이 잡는다).

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 163 passed (F02 테스트 파일 4개만 돌리면 89 passed)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 22 files already formatted
uv run mypy src                  → Success: no issues found in 11 source files
uv run mypy --strict tests       → Success: no issues found in 11 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 163 passed (시드 42 월드 골든 값 포함), uv.lock 변경 없음

# 초안 맵 실측 (T-F02-01·04)
20×20, 벽 36칸, 시작점 (2,2)·(17,2)·(2,17), 탈출구 후보 (10,0)·(0,10)·(19,10)·(10,19), 자원 후보 357칸
좌석별 탈출구 후보까지 BFS 거리 평균 17.5 / 17.0 / 17.0 (설계 문서 값과 같음)
시드 1000~1029에서 고른 탈출구: 후보 4곳 모두 나옴
```

### 알려진 문제

- `ScenarioConfig`를 생성자나 `dataclasses.replace()`로 직접 만들면 범위 검증을 거치지 않는다. `generate_world()`는 맵 관련 조건(`validate_map`)만 다시 확인한다. 설정은 `load_scenario_config()`로 만든다.
- `to_dict()`의 `scenario.map`은 설정 파일 기준 상대 경로라서 manifest만으로는 맵 파일 위치를 알 수 없다. 내용은 `map_sha256`으로 확인한다. F08에서 설정 파일 경로도 기록할지 정한다.
- 덮어쓰기 값이 `None`이면 타입 오류다. F07은 주지 않은 CLI 옵션(`--max-ticks` 등)을 덮어쓰기에서 빼고 넘겨야 한다.
- DD-17(탈출구를 후보 중 시드로 고름)은 여전히 REVIEW.md 사용자 결정 2의 기본값으로 진행 중이다. 거절되면 `exits.count = 4`나 후보 1개짜리 맵으로 바꾸면 되고 코드 변경은 없다.

### 다음 후보

- F03 행동 검증과 충돌 해소 (#4). F01에만 의존하므로 지금 시작할 수 있다. F07은 F02·F05·F06이 모두 머지된 뒤다.

## 2026-12-16 F03 행동 검증과 충돌 해소

이슈 #4 · PR #26 · 브랜치 `feature/06_action-resolution` · 설계 `docs/design/F03-action-resolution.md`, DD-04·05·06·07·08·09

### 바뀐 구조

- `src/mas_sandbox/core/actions.py`: `ActionType`, `Action`(`move()`·`collect()`·`wait()`·`extract()`, `to_dict()`/`from_dict()`), `ActionParseError`(`ValueError` 하위), `CANDIDATE_ACTIONS`(후보 7개, DD-09 순서), `Outcome`(DD-06), `LocalView` Protocol, `precondition_failure()`
- `src/mas_sandbox/core/resolver.py`: `WorldView`(월드 상태용 `LocalView`), `Resolution`, `resolve()`
- 테스트: `tests/unit/test_actions.py`(T-F03-01, 판정 순서·읽는 칸 검사), `tests/unit/test_resolver.py`(T-F03-02~07, 입력 검사). `test_core_imports.py`가 새 모듈 두 개도 검사 대상에 있는지 확인한다.
- PLAN §14.1 "좌표 경계 및 벽 이동 검증", "동일 목적지 충돌의 단일 승자 보장", "시작 시 점유된 셀 진입, 위치 교환, 연쇄 이동 불허"를 체크했다. "잘못된 행동과 정책 예외의 안전한 fallback"은 F07과 함께 체크한다.

### 결정과 이유

- `Action.to_dict()`는 타입과 방향 모두 Enum 이름(`"MOVE"`, `"E"`)으로 쓴다(DD-13 "Enum은 이름"). `Direction`의 값은 `(dx, dy)` tuple이라 값으로 쓰면 `[1, 0]`이 되어 읽기 어렵고, PLAN §8.2 예시도 `"E"`다. `Action`은 `@final`이다. 하위 클래스 인스턴스는 같은 행동이어도 dataclass `==`가 False라 legal_actions 비교가 어긋난다.
- `from_dict()`는 대소문자를 구분하고(`"move"` 거절), MOVE가 아닌 행동에 `"direction": null`이 와도 거절한다. 키는 `type`·`direction`만 받는다. 매핑이 아닌 값과 str이 아닌 키도 `ActionParseError`다. Phase 5에서 LLM 응답을 관대하게 받고 싶으면 파싱 앞단에서 정규화하고, 이 함수는 엄격하게 둔다. 오류 메시지의 값은 `reprlib.repr`로 줄인다(10만 자짜리 타입 문자열도 메시지는 200자 미만).
- `CANDIDATE_ACTIONS`를 `actions.py`에 두었다. F04 legal_actions(DD-09 순서), F05 T-F05-12, F06 RandomPolicy가 같은 7개를 같은 순서로 써야 해서 한곳에 둔다. 설계 문서 인터페이스와 F04 4단계에 이름을 적었다.
- `precondition_failure()`는 현재 칸과 인접 4칸만 읽는다(테스트로 확인). 맵 밖 목적지는 `tile_at()`을 부르기 전에 `OUT_OF_BOUNDS`로 끝난다. 그래서 `vision_radius >= 1`인 관측 뷰로도 같은 판정이 나온다(DD-09 보장 조건). SUPPLY 만충은 `energy >= max_energy`로 본다.
- `resolve()`의 입력 검사: `actions`의 키가 ACTIVE Agent가 아니면 `ValueError`, 값이 `Action`이 아니면 `TypeError`, `priority`가 문자열 하나면 `TypeError`(글자 단위 id가 되므로, `WorldSpec.agent_ids`와 같은 규칙), `priority`에 중복이 있거나 행동한 Agent가 빠져 있으면 `ValueError`다. `priority`에 다른 id(비활성 Agent 등)가 더 있는 것은 허용한다. F05 `collision_priority()`는 전체 agent_id를 돌려주기 때문이다. ACTIVE Agent 일부만 행동을 내는 것도 허용하고(행동을 안 낸 Agent도 제자리를 점유), "ACTIVE 전원이 정확히 한 번"(DD-08)은 F05 `step()`이 검사한다. 테스트에서 막는 역할만 하는 Agent에 일일이 WAIT을 주지 않아도 되고, 엔진 계약은 엔진 한곳에서 검사한다.
- 결과 dict는 agent_id 순이다. 전제조건 판정도 정렬된 id 순으로 돈다. 다만 판정은 Tick 시작 상태만 보고 승자는 `priority`로 정하므로, 순회 순서를 바꿔도 결과는 같다(변형 테스트로 확인: 순회만 삽입 순서로 바꾼 코드는 모든 테스트를 통과하고, 승자를 "먼저 들어온 경쟁자"로 바꾸면 T-F03-06이 실패한다).
- T-F03-07 무작위 상태: 칸은 벽 20%·탈출구 10%, Agent 2~6명(ACTIVE 75%), 에너지 1·50·99·100 중 하나, 자원은 열린 칸의 1/3. 처음에는 행동을 후보 7개에서 고르게 뽑았는데 500개 중 `COLLISION_LOST`가 6건뿐이었다. 행동의 2/3를 MOVE에서 뽑게 바꿔 21건이 되었고, 테스트가 모든 Outcome이 한 번 이상 나왔는지와 `COLLISION_LOST` 10건 이상을 단언한다. 실패 이유는 `precondition_failure`가 아니라 상태에서 직접 계산한 기준(`expected_failure`)과 비교하고, 성공한 COLLECT·EXTRACT가 자원·탈출구 위였는지도 확인한다. 같은 함수를 기준으로 삼으면 `resolve`가 그 함수를 연결했는지만 보게 되기 때문이다.
- 변형 테스트(코드를 일부러 틀리게 바꿔 테스트가 실패하는지 확인): 우선순위 역전, 경쟁자 전원 성공, 점유 판정 제거, 비활성 Agent를 점유로 봄, 벽 판정 제거, SUPPLY 만충을 `>`로 바꿈, 탈출구 판정 제거, 자원 없는 칸 COLLECT 허용 — 모두 하나 이상의 테스트가 실패했다(뒤의 세 가지는 T-F03-07 하나만으로도 실패).
- 독립 코드 리뷰(code-reviewer 에이전트, 승인, 차단 0·중간 1·낮음 11)를 반영했다. 중간: PROGRESS 자리표시자. 반영한 낮음: 문자열 priority 거절, 오류 메시지 길이 제한, T-F03-07 독립 기준, 후보 7개 JSON 왕복, `Action` `@final`, `to_dict` 타입 이름을 `.name`으로, `LocalView.tile_at`을 맵 밖으로 부르지 않는다는 계약 명시. 반영하지 않은 지적은 아래 "알려진 문제"와 "다음 후보"에 적었다. 리뷰어는 무작위 상태 2000개를 행동 맵 삽입 순서를 뒤집어 `PYTHONHASHSEED` 0·1·999·random으로 돌려 결과 해시가 같음도 확인했다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 255 passed (F03 테스트 파일 2개만 돌리면 92 passed)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 26 files already formatted
uv run mypy src                  → Success: no issues found in 13 source files
uv run mypy --strict tests       → Success: no issues found in 13 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 255 passed, uv.lock 변경 없음
```

### 알려진 문제

- `WorldView`는 비활성 Agent로도 만들 수 있다. 엔진은 ACTIVE Agent만 판정하므로 문제가 없지만, 비활성 Agent의 전제조건 결과에는 뜻이 없다.
- `Outcome`의 지표 분류(Invalid/Conflict, DD-06 표)는 코드에 넣지 않았다. F09에서 지표를 만들 때 `Outcome` 옆에 `INVALID_OUTCOMES` 같은 상수로 두는 것을 검토한다.
- `resolve()`는 Agent마다 `WorldView`를 새로 만들어 점유 집합을 다시 계산한다(O(n²)). Agent 3명에서는 무시할 수준이고, 인원을 늘리는 Phase에서 측정 후 한 번만 계산하게 바꾼다.
- `AgentState.position`에 `Position`이 아닌 tuple·list가 들어오면 `resolve()`에서 `AttributeError`·`TypeError`가 난다(F01부터 있던 성질). F10이 `initial_state.json`에서 상태를 다시 만들 때 반드시 `Position(...)`으로 감싸야 한다.
- Phase 5 LLM 파서 메모: `{"type": "WAIT", "direction": null}`처럼 LLM이 자주 내는 형태는 `from_dict` 앞에서 정규화한다. `json.loads`는 중복 키를 마지막 값으로 덮어써서 `{"type":"WAIT","type":"MOVE",...}`가 조용히 MOVE가 되므로 `object_pairs_hook`으로 중복 키를 거절한다.

### 다음 후보

- F04 관측과 정보 격리 (#5)와 F05 Tick 엔진과 종료 규칙 (#6)은 둘 다 F03에만 의존한다. F03이 develop에 머지되면 번호가 앞선 F04부터 시작할 수 있다.
- F04 구현 때 `legal_actions(view: LocalView) -> tuple[Action, ...]`(후보 7개를 `precondition_failure`로 거르는 함수)를 `core.actions`에 두면 F04 관측, T-F04-07, F06 정책이 같은 필터를 각자 쓰지 않아도 된다(리뷰 제안).

## 2026-12-16 F04 관측과 정보 격리

이슈 #5 · PR #28 · 브랜치 `feature/07_observation` · 설계 `docs/design/F04-observation.md`, DD-02·04·09·10·14

### 바뀐 구조

- `src/mas_sandbox/core/observation.py`: `SelfView`, `TileView`, `ResourceView`, `AgentView`, `PublicRules`(`to_dict()`), `Observation`(`LocalView` 구현, `to_dict()`), `public_rules_from()`, `build_observation()`, `build_all()`
- `src/mas_sandbox/core/actions.py`: `legal_actions(view)` 추가(`CANDIDATE_ACTIONS` 중 `precondition_failure()`를 통과하는 것, 같은 순서)
- 테스트: `tests/unit/test_observation.py`(T-F04-01~10, `public_rules` 검사, 관측 뷰의 `LocalView` 동작, 손으로 만든 관측, 초안 맵 시드 42). `test_core_imports.py`가 `observation`도 검사 대상에 있는지 확인한다.
- PLAN §14.1 "시야 밖 자원 및 다른 Agent 내부 상태 비노출", "관측 객체 변경이 원본 상태에 영향을 주지 않는지 확인"을 체크했다. "같은 Tick 동일 스냅샷"은 F07과 함께, Phase 1 "관측 생성, 행동 검증, 동시 이동 충돌 처리"와 "`Observation` 모델" 항목은 F05와 함께 체크한다.

### 결정과 이유

- `legal_actions(view)`를 `core.actions`에 두었다(F03 리뷰 제안을 저장소 문서 기준으로 판단). DD-09는 판정을 `precondition_failure()` 하나로 하라고 하고, 후보(`CANDIDATE_ACTIONS`)와 판정 함수가 이미 `actions.py`에 있다. 거르는 함수까지 같은 모듈에 두면 후보나 순서를 바꿀 때 legal_actions가 따로 놀지 않는다. 뷰에 무관해서 `WorldView`로도 부를 수 있다. F04 설계 4단계와 F03 설계 인터페이스에 이름을 적었다.
- `Observation.legal_actions`는 `field(init=False)`이고 `__post_init__`에서 관측 자신을 뷰로 `legal_actions(self)`를 불러 채운다. 처음에는 빈 tuple로 만든 뒤 `replace()`로 채웠는데, 독립 리뷰가 "손으로 만든 관측(F06 T-F06-03)이 벽 쪽 MOVE를 legal로 넣어도 통과한다"고 지적했다. 지금은 legal_actions가 관측에 담긴 정보만으로 정해진다는 것(PLAN §5.7)이 코드 구조로 보장되고, mypy도 `legal_actions=` 인자를 막는다. 대신 현재 칸과 맵 안 인접 칸이 `visible_tiles`에 없으면 생성할 때 `KeyError`다.
- 관측 뷰의 `tile_at`·`resource_at`·`is_occupied`는 보이지 않는 칸이면 모두 `KeyError`다. `resource_at`이 보이지 않는 칸에 `None`을 주면 "자원 없음"과 "모름"이 섞여 정책이 틀린 추론을 한다. `in_bounds`·`max_energy`는 `public_rules`로 답한다.
- `build_observation()`은 ACTIVE가 아닌 Agent면 `ValueError`다. 비활성 Agent는 결정하지 않으므로(DD-02·04) 관측에 뜻이 없다. F11에 주의 사항을 적었다.
- `build_observation()`은 `public_rules`가 `public_rules_from(spec, 그 점수 가중치)`와 다르면 `ValueError`다. 관측 뷰의 `in_bounds`·`max_energy`가 `public_rules`에서 나오므로 이 검사가 DD-09 보장(관측 판정 = 월드 판정)의 전제다. F10이 기록에서 다시 만든 `spec`과 `public_rules`가 어긋나는 경우도 여기서 잡힌다.
- 시야 반경 0은 `ValueError`다(인접 칸이 안 보이면 legal_actions를 관측만으로 정할 수 없다, DD-09). 설정은 이미 F02에서 1~20만 받는다.
- `Observation`은 생성할 때 목록을 tuple로 복사하고 `(y, x)` 순으로 정렬한다. 손으로 만든 관측도 `build_observation()`과 같은 순서가 된다. 보이는 칸 계산은 `dy`, `dx` 이중 반복이라 처음부터 `(y, x)` 순이고, `frozenset`은 Agent 위치 포함 검사에만 쓴다(DD-14).
- `to_dict()`는 좌표 `[x, y]`, Enum 이름, 행동은 `Action.to_dict()`. 칸·자원·Agent를 객체 목록으로 써서 LLM 입력으로 읽기 쉽게 했다. 초안 맵 시드 42의 tick 0 관측은 정규화 JSON으로 Agent당 1,298~1,409바이트라, `record_observations`가 참이면 Agent 3명 × 200 Tick에 약 0.8MB다.
- T-F04-04는 키를 경로째 고정한다(`visible_agents[].agent_id`). 평평한 키 집합이면 `visible_agents` 항목에 `energy`가 들어가도 `self_state.energy` 때문에 통과한다(리뷰 지적). 더해서 클래스별 dataclass 필드 이름도 고정한다. 필드를 하나 더하면 `to_dict()`에 안 넣어도 정책이 속성으로 읽을 수 있기 때문이다.
- T-F04-05는 관측에서 dataclass 필드·tuple을 따라 닿는 모든 객체가 불변(frozen dataclass, tuple, Enum, int, str, None)이고 필드 밖 숨은 속성이 없으며 `WorldState`·`WorldSpec`·`GridMap`·`AgentState`를 참조하지 않는지 확인한다. 그래서 두 관측이 공유하는 객체(`PublicRules`, `Action` 등)도 불변뿐이다.
- T-F04-07: 격자 3~8 × 3~8(벽 20%·탈출구 10%), Agent 1~6명(ACTIVE 75%), 에너지 1·50·99·100, 반경 1~3, `DeterministicRng(20261216)`로 200개. 관측 504개 × 후보 7개에서 legal ⇔ `precondition_failure(WorldView) is None`이고, 정적 실패 6가지가 모두 10번 이상 나왔는지(가장 적은 `SUPPLY_FULL` 22번), 반경 1 사례가 300번 이상인지 단언한다. 덧붙여 행동을 하나씩 골라 `resolve()`에 넣고 legal 행동은 SUCCESS·COLLISION_LOST로만, 나머지는 Invalid로만 끝나는지(DD-09 보장) 확인한다.
- 변형 테스트(코드를 일부러 틀리게 바꿔 테스트가 실패하는지 확인): 시야 반경 1 줄임, 비활성 Agent 노출, 자기 자신 노출, tick을 `state.tick`으로, 보이지 않는 칸 자원을 `None`으로, 점유 무시, `visible_agents` 정렬 제거, `public_rules` 검사 제거, 반경 0 허용, `AgentView`에 `energy` 필드, legal_actions를 후보 7개 전부로, 자원 수량 누락, `to_dict()`의 `visible_agents`에 `energy` 키 — 13가지 모두 테스트가 실패했다.
- 독립 코드 리뷰(code-reviewer 에이전트, 승인, 차단 0·중간 2·낮음 5)를 반영했다. 중간: PROGRESS 미작성(이 절), legal_actions 생성자 인자(위). 반영한 낮음: 키 경로 검사, "다음 상태" 테스트의 틀린 주석, F11 주의 사항. 리뷰어는 무작위 월드 300개의 `build_all` 결과 해시가 `PYTHONHASHSEED` 0·1·999·random에서 같은 것도 확인했다. 반영하지 않은 지적은 아래 "알려진 문제"에 적었다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 293 passed (F04 테스트 파일만 돌리면 38 passed)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 28 files already formatted
uv run mypy src                  → Success: no issues found in 14 source files
uv run mypy --strict tests       → Success: no issues found in 14 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 293 passed, uv.lock 변경 없음

# 초안 맵 시드 42, tick 0 관측 (README 예시)
agent_01 (2,2): 보이는 칸 23, 자원 3, legal MOVE N·E·S·W, WAIT
```

### 알려진 문제

- `PublicRules`에 `from_dict()`가 없다. F10이 `initial_state.json`에서 `PublicRules(**d)`로 만들면 float·문자열도 들어간다. F10에서 키·int 타입을 엄격히 보는 `from_dict()`를 더한다(점수 가중치는 spec에 없어서 `build_observation()`의 규칙 검사로도 못 잡는다).
- 관측 뷰의 `tile_at`·`resource_at`·`is_occupied`는 tuple을 선형 탐색한다(칸 25개 이하라 지금은 무시할 수준). F06 BFS가 많이 부르면 정책 쪽에서 dict로 한 번 바꿔 쓴다. `Observation`에 캐시 dict를 두면 T-F04-05의 숨은 속성 검사에 걸린다.
- "관측을 만든 뒤 다음 상태로 진행" 테스트는 엔진이 없어 다음 상태를 손으로 만든다. F05 이후 `engine.step()`으로 바꿀 수 있다.
- `Observation`을 직접 만들 때 `visible_tiles`에 칸이 겹치거나 시야 밖 칸이 섞여도 검사하지 않는다. `build_observation()`이 만든 관측에는 생기지 않는다.

### 다음 후보

- F05 Tick 엔진과 종료 규칙 (#6). F03에만 의존하므로 지금 시작할 수 있다.
- F06 정책 인터페이스, Random·Greedy, BFS (#7)는 F04가 develop에 머지되면 시작할 수 있다. F07은 F02·F05·F06이 모두 머지된 뒤다.

## 2026-12-16 F05 Tick 엔진과 종료 규칙

이슈 #6 · PR #30 · 브랜치 `feature/08_tick-engine` · 설계 `docs/design/F05-tick-engine.md`, DD-03·04·07·08·13·14·15

### 바뀐 구조

- `src/mas_sandbox/core/engine.py`: `AgentTickRecord`, `ResourceChange`, `TickResult`, `TerminationReason`, `collision_priority()`, `step()`
- 테스트: `tests/unit/test_engine.py`(T-F05-01~10·13, 입력 검사), `tests/integration/test_engine_invariants.py`(T-F05-12), `tests/integration/test_engine_determinism.py`(T-F05-11). `test_core_imports.py`가 `engine`도 검사 대상에 있는지 확인한다.
- PLAN §13 Phase 1 남은 네 항목(모델, 관측·검증·충돌, 수집·소모·탈출·종료, 불변식·재현성), §14.1 네 항목(스택·음수·상한, 마지막 에너지, 상태와 이후 행동 금지, 시드·입력 순서 결정론), §14.2 세 항목(서로 다른 통과 가능 칸, 에너지·자원 범위, 최대 Tick TIMED_OUT)을 체크했다. Phase 1이 모두 체크되었다.

### 결정과 이유

- `step()`은 Tick 시작 상태로 `resolve()`(F03)를 한 번 부른 뒤, 정렬된 Agent 순서로 DD-03의 1~4단계를 적용한다. 판정이 Tick 시작 상태만 보므로 같은 Tick 안에서 비활성이 된 Agent의 칸이 그 Tick에는 막혀 있고 다음 Tick부터 풀리는 것(DD-04)은 따로 코드가 없다. 비활성 Agent는 기록(`records`)에 넣지 않고 상태를 그대로 옮긴다.
- 입력 검사(DECISIONS.md DD-08에 한 줄 더함): DD-08(행동 맵 키 = ACTIVE 집합, 값은 `Action`) 말고도 ① 이미 끝난 상태(`tick >= max_ticks` 또는 ACTIVE 없음) ② `spec.agent_ids`와 상태의 Agent 구성이 다른 상태 ③ ACTIVE Agent가 맵 밖·벽에 있거나 둘 이상 겹친 상태를 `ValueError`로 거절한다. COLLECT 적용은 "칸마다 ACTIVE Agent 하나"를 전제하므로, F10이 손상된 기록에서 만든 상태가 엉뚱하게 자원을 두 번 줄이기 전에 멈추게 했다. Agent 3명에서 비용은 무시할 수준이다. 에너지 범위 같은 나머지 상태 불변식은 검사하지 않고 T-F05-12가 출력 쪽에서 확인한다.
- 검사 메시지와 판정은 행동 맵 키를 정렬해서 본다. 누락·잉여 id 목록이 삽입 순서에 기대지 않는다.
- `resource_changes`는 `(y, x)` 순이다(DD-14). 칸마다 ACTIVE Agent가 하나라 한 칸에 변화는 최대 하나다. `amount_after == 0`이면 그 자원은 상태에서 지워졌다(DD-15).
- `collision_priority()`는 비활성 Agent까지 전체 agent_id를 담는다(DD-07 "전체 agent_id"). `resolve()`가 priority에 다른 id가 더 있는 것을 허용하므로 그대로 넘긴다. 시드 `derive_seed(2026, "collision")`의 Tick 1~3 순서를 골든 값으로 고정했다.
- `static_hash`는 직전에 받은 spec 객체 하나와 그 해시를 모듈에 저장해 두고, 같은 객체(`is`)가 오면 다시 쓴다. 에피소드 동안 같은 spec 객체로 매 Tick 부르므로 계산은 에피소드마다 한 번이다(`static_hash` 약 71µs). 처음에는 `functools.lru_cache`로 spec 값을 키로 캐시했는데, 독립 리뷰가 `Rules(energy_per_tick=True)`처럼 `==`로는 같지만 정규화 JSON이 다른 spec이 앞서 계산된 해시를 받는 것을 재현했다(정상 경로의 설정 로드는 bool을 막지만 직접 만든 spec이나 F10이 느슨하게 읽은 기록은 아님). 값 캐시는 적중해도 격자 400칸을 해시하느라 약 12µs가 들었다. 객체 동일성 캐시로 바꿔 두 문제가 함께 없어졌고 `step()`이 약 49µs → 37µs가 되었다. spec을 번갈아 넘겨도 체크섬이 그 spec의 해시로 계산되는지 테스트한다.
- T-F05-12는 두 종류 월드를 시드 50개씩 돌린다. 초안 맵(홀수 시드는 `scenario.max_ticks = 60`)은 4,200 Tick, 작은 무작위 월드(3~8 × 3~8, Agent 2~6명, 스택 1~3, `max_ticks` 5~40, 소모 1~3)는 약 1,070 Tick이다. 불변식은 엔진 코드를 쓰지 않고 이전 상태와 결과만으로 계산한다: 서로 다른 통과 가능 칸, 에너지 범위, 기록과 상태의 전후 값 일치, 이동 거리 0·1과 applied의 관계, 상태 전환 조건(탈출은 EXIT 위 EXTRACT, 소진은 에너지 0, 시간 초과는 마지막 Tick), 에너지 계산식, 비활성 Agent 불변, 자원 총량이 수집 횟수만큼만 감소, 체크섬 재계산, 종료 조건. 적용된 EXTRACT와 EXTRACTED 전환은 양방향으로 확인한다. 빈 통과가 아니도록 세는 값: 초안 맵에서 `MAX_TICKS` 25번·`ALL_INACTIVE` 1번 이상, 소진·시간 초과 전환, 작은 월드에서 SUPPLY_FULL 말고 모든 Outcome(`BLOCKED_OCCUPIED` 50번·`COLLISION_LOST` 5번 이상), 이 Tick에 ACTIVE에서 바뀐 전환이 비활성 상태별 20번 이상(실측 탈출 35·소진 48·시간 초과 73), 종료 이유 2가지, 스택 제거·감소 모두. 처음부터 비활성으로 만든 Agent는 전환으로 세지 않는다.
- SUPPLY_FULL은 에너지가 `max_energy`인 Tick 1에만 날 수 있어(DD-05) 무작위 행동 에피소드로는 거의 나오지 않는다. T-F05-12의 필수 목록에서 빼고 단위 테스트(`test_failed_collect_changes_nothing`)로 확인한다.
- T-F05-10은 처음에 초안 맵 하나로만 돌렸는데, 엔진이 충돌 승자를 "행동 맵에 먼저 들어온 Agent"로 정하게 바꾼 변형 코드로도 통과했다(충돌이 거의 없음). 5×5 맵에 Agent 5명을 둔 사례를 행동 시드 10개로 더하고 `COLLISION_LOST` 20번 이상을 단언하자 그 변형이 실패했다. T-F05-11(5명 에피소드 포함)은 처음부터 이 변형을 잡았다.
- 행동 효과의 `match`는 `case _: assert_never(...)`로 끝난다. `ActionType`에 멤버를 더하고 엔진을 고치지 않으면 mypy가 잡는다.
- T-F05-11은 행동을 정렬된 id 순으로 난수에서 뽑고(결과 고정), 행동 맵에는 id `set` 순회 순서로 넣는다(삽입 순서만 흔듦). 두 프로세스의 문자열 해시가 다르고, 5명 에피소드의 삽입 순서가 실제로 달랐는지도 단언한다.
- T-F05-13은 (초기 에너지, max_ticks) = (100, 200), (100, 100), (100, 30), (12, 200) 네 경우다. runner는 LOOT 2개를 모아 Tick 11에 탈출(에너지 = 초기 − 10, F02 `score()` 40점), waiter는 초기 에너지 ≤ max_ticks면 그 Tick에 EXHAUSTED, 아니면 max_ticks에 TIMED_OUT(에너지 = 초기 − max_ticks). 종료 Tick이 max_ticks와 같으면 이유는 `MAX_TICKS`다.
- 변형 테스트(엔진 코드를 일부러 틀리게 바꿔 테스트가 실패하는지 확인) 21가지가 모두 실패했다: 탈출 Tick 에너지 소모, 회복 상한 제거, 시간 초과를 소진보다 먼저, 0 아래로 내려감, `ALL_INACTIVE`를 `MAX_TICKS`보다 먼저, 우선순위를 `state.tick`으로, 우선순위 역순, id 순 우선순위, 누락·잉여 검사 제거, max_ticks 도달 검사 완화, 겹침 검사 제거, 시간 초과 Tick 하나 앞당김, 자원 변화 정렬 제거, SUPPLY에 인벤토리 +1, `collected` 미기록, `amount_after` 오류, `position_before` 오류, `submitted`에 applied 기록, 이전 상태의 체크섬, spec·상태 Agent 구성 검사 제거. 위 삽입 순서 변형, 리뷰 뒤 더한 "EXTRACT 효과 없음"(T-F05-12 단독으로도 실패), "캐시가 spec을 보지 않음"까지 24가지.

- 독립 코드 리뷰(code-reviewer 에이전트, 승인, 차단 0·중간 1·낮음 9)를 반영했다. 중간: T-F05-12가 "EXTRACTED면 EXTRACT" 한 방향만 보고, 비활성 상태 카운터가 처음부터 비활성인 Agent까지 세어 EXTRACT 효과를 지운 엔진으로도 통과하던 것(위). 반영한 낮음: 값 캐시의 타입 혼동(위), 항상 참이던 "Tick마다 체크섬이 다르다" 단언 삭제(체크섬에 tick이 들어감), DD-08 갱신, `assert_never`. 반영하지 않은 지적은 아래 "알려진 문제"에 적었다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 344 passed (F05 테스트 파일 3개만 돌리면 51 passed)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 32 files already formatted
uv run mypy src                  → Success: no issues found in 15 source files
uv run mypy --strict tests       → Success: no issues found in 17 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 344 passed (우선순위 골든 값 포함), uv.lock 변경 없음

# 성능 (초안 맵, Agent 3·자원 20)
step() 단독 약 37µs/Tick(객체 동일성 캐시 적용 후, 값 캐시일 때 49µs)

# 초안 맵 시드 42, 첫 Tick에 E·N·COLLECT 뒤 전원 WAIT (README 예시)
Tick 1 우선순위 agent_02, agent_03, agent_01 → Tick 100에 전원 EXHAUSTED, ALL_INACTIVE
```

### 알려진 문제

- 입력 상태의 에너지 범위(0~max_energy, ACTIVE면 1 이상)와 자원 칸의 통과 가능 여부는 검사하지 않는다. 정상 경로(F02 월드 생성 → `step()` 반복)에서는 생기지 않고, F10 리플레이는 체크섬 비교로 손상을 잡는다.
- `TickResult`는 `WorldState`를 담아 `hash()`가 `TypeError`다(F01부터 있던 `WorldState` 성질). `==` 비교는 된다.
- `Rules`는 필드에 `bool`·float이 들어와도 거절하지 않는다(F01 알려진 문제). 엔진 캐시 문제는 없어졌지만 체크섬이 `true`로 달라지는 것은 그대로다. F10이 `initial_state.json`에서 `Rules`를 다시 만들 때 int만 받게 한다.
- F08·F10은 `static_hash`를 에피소드마다 한 번 직접 계산한다. 엔진 캐시(`_static_hash`)는 공개하지 않았다(리뷰 제안, 호출 횟수가 에피소드당 한 번이라 이득이 없음).
- 행동 맵 키에 str이 아닌 값이 섞이면 `sorted()`가 문서에 없는 `TypeError`를 낸다. 타입 검사(mypy)가 막는 경로라 그대로 두었다.
- F04 PROGRESS의 "관측을 만든 뒤 다음 상태로 진행" 테스트는 여전히 다음 상태를 손으로 만든다. 엔진이 생겼으니 F07에서 Runner 테스트로 대신하거나 그때 바꾼다.

### 다음 후보

- F06 정책 인터페이스, Random·Greedy, BFS (#7). F04에만 의존하고 F04가 develop에 머지되어 있으므로 지금 시작할 수 있다.
- F07 에피소드 Runner와 `run` 명령 (#8)은 F02·F05·F06이 모두 머지된 뒤다. F05가 머지되면 F06만 남는다.

## 2026-12-16 F06 정책 인터페이스, Random·Greedy, BFS

이슈 #7 · PR #32 · 브랜치 `feature/09_policies` · 설계 `docs/design/F06-policies.md`, DD-01·05·09·24·25·30

### 바뀐 구조

- `src/mas_sandbox/policies/` 새 패키지
  - `base.py`: `PolicyDecision`, `AgentPolicy`(Protocol), `PolicyNotResetError`, `MetadataValue`
  - `pathfinding.py`: `BfsTree`(`nearest()`, `path_to()`), `bfs_tree()`, `bfs_path()`
  - `random_policy.py`: `RandomPolicy`
  - `greedy.py`: `GreedyPolicy`(`low_energy=30, return_loot=3, critical_energy=20`)
  - `__init__.py`: 등록표 `make_policy()`, `available_policies()`, `policy_param_names()`, `PolicyConfigError`
- 테스트: `tests/unit/test_pathfinding.py`(T-F06-01), `tests/unit/test_policies.py`(T-F06-02~04), `tests/unit/test_policy_isolation.py`(T-F06-05·06), `tests/integration/test_policy_episodes.py`(초안 맵에서 정책 + 관측 + 엔진)
- PLAN §13 Phase 2 "공통 정책 인터페이스 및 Agent별 정책 인스턴스", "RandomPolicy, GreedyPolicy, BFS", §14.1 "BFS의 벽 회피, 경로 미발견 및 시작=목표 처리"를 체크했다.

### 결정과 이유

- `AgentPolicy`에 `params`(기본값까지 채운 실제 파라미터)를 더했다. DD-25는 Greedy 임계값을 manifest에 남기라고 하는데, Runner가 받은 `policy_params`만 기록하면 기본값을 쓴 Agent는 빈 dict가 되어 나중에 기본값이 바뀌면 기록만으로 실제 값을 알 수 없다. F08 설계의 `lineup[].params`에 이 속성을 쓰라고 적었다. `policy_id`·`version`도 읽기 전용 속성으로 선언해 구현은 `Final` 클래스 상수로 둔다(불변 문자열이라 DD-30의 "클래스 수준 가변 상태"가 아니다).
- BFS는 `bfs_tree()`(시작점에서 끝까지 한 번)와 그 위의 `bfs_path()`로 나눴다. Greedy는 트리를 한 번 만들어 SUPPLY·EXIT·LOOT 후보를 모두 비교한다(설계 "BFS 거리를 한 번 계산"). 부모는 처음 발견할 때 정하고, 탐색을 일찍 멈추든 끝까지 하든 같은 부모가 나오므로 `tree.path_to(t) == bfs_path(…, [t])`가 모든 칸에서 성립한다(테스트로 확인).
- 같은 거리 목표는 BFS 발견 순서가 아니라 `min((거리, y, x))`로 고른다. 레벨 BFS의 발견 순서는 대부분 `(y, x)` 순과 같지만 항상은 아니다. 발견은 `(3,1)`이 먼저인데 `(y, x)`는 `(1,1)`이 작은 입력을 테스트에 넣어 둘을 구분했다.
- 시작 칸은 `passable`과 무관하게 출발점이다. 정책은 자기 칸에서 출발하고, 자기 칸이 "다른 Agent가 없는 칸" 계산에 들어가는지에 기대지 않게 했다.
- Greedy rule 1에 `energy < max_energy` 조건을 더했다. 기본 임계값(30)으로는 효과가 없지만, `low_energy`를 `max_energy` 이상으로 준 설정에서 에너지가 가득일 때 SUPPLY 칸에서 COLLECT(SUPPLY_FULL, DD-05)를 반복하지 않게 한다. 이 조건으로 Greedy가 내는 행동은 모든 경우 legal이다(무작위 관측 1,000개 × 파라미터 3가지로 확인).
- Greedy가 내는 MOVE는 경로 첫 칸 방향이다. 경로의 칸은 보이는 EMPTY·EXIT이고 다른 Agent가 없으므로 legal_actions 판정(맵 안, 벽 아님, 점유 아님)과 같은 조건이다. 따라서 Greedy는 BLOCKED_* 실패를 내지 않고, 실패는 충돌 패배(COLLISION_LOST)뿐이다.
- `make_policy()`는 허용 파라미터를 생성자의 키워드 전용 인자(`inspect.signature`)에서 읽는다. 정책을 더할 때 등록표 한 줄만 넣으면 되고, 허용 목록과 생성자가 따로 놀 수 없다. 생성자의 `TypeError`·`ValueError`(정수 아님, bool, 음수)는 `PolicyConfigError`(`ValueError` 하위)로 감싸 F07 CLI가 종료 코드 2로 바꿀 수 있게 했다. float `30.0`도 거절한다(TOML에서 실수로 쓴 값을 조용히 받지 않는다).
- `PolicyDecision.metadata`는 생성할 때 새 dict로 복사한다. Runner가 기록한 뒤 정책이 원본 dict를 고쳐도 기록이 바뀌지 않는다. 처음에는 읽기 전용 `MappingProxyType`으로 감쌌는데, 독립 리뷰가 그러면 `pickle`·`copy.deepcopy`·`dataclasses.asdict`가 모두 `TypeError`라서 F07·F08이 기록을 복사·직렬화할 때 첫 Tick에 깨진다고 재현했다. 프록시에 `__reduce__`를 더해도 `asdict`는 여전히 깨지므로 일반 dict 사본으로 바꾸고 세 가지 왕복 테스트를 넣었다. 값 변경은 타입(`Mapping`)으로만 막는다.
- `metadata`의 키는 `str`, 값은 `str`·`int`·`bool`이 아니면 `PolicyDecision` 생성에서 `TypeError`다(리뷰 반영). F08의 정규화 JSON은 float를 거절하므로, 검사가 없으면 오류가 기록 단계에서 나 기록기가 멈춘다. 생성 시점에 막으면 `decide()` 안의 예외라 Runner가 POLICY_ERROR로 처리한다(DD-24). `action`의 타입은 일부러 검사하지 않는다. Runner가 BAD_RETURN으로 가르는 몫이다.
- `decide()`를 `reset()` 전에 부르면 `PolicyNotResetError`(`RuntimeError` 하위)다. F07에서는 DD-24대로 POLICY_ERROR가 된다.
- 격리 검사(T-F06-05·06)는 세 겹이다(③은 리뷰 반영으로 넓혔다). ① AST import 검사: `from mas_sandbox.core import engine`도 잡도록 `from 패키지 import 이름`을 `패키지.이름`으로 본다. ② 새 프로세스에서 `mas_sandbox.policies`만 import한 뒤 `sys.modules`에 엔진·리졸버·시나리오·runner·telemetry·viewer·cli가 없는지 본다(간접 경로). ③ AST로 `random` 모듈 import·속성 접근, `global`·`nonlocal`, 모듈·클래스 본문(함수 밖, if·try·with 안 포함)의 가변 컨테이너 대입(리스트·dict·set 리터럴과 컴프리헨션, `list()`·`dict()`·`defaultdict()` 등), 가변 기본 인자(`memory=[]`), 메서드에서 클래스 속성 대입(`ClassName.x =`, `type(self).x +=`, `self.__class__.x =`), `functools.cache`·`lru_cache`를 찾는다. F13 Planner처럼 기억을 가진 정책이 `memory=[]` 기본값으로 모든 인스턴스가 한 리스트를 나눠 쓰는 실수를 행동 테스트보다 먼저 잡기 위해서다. `__all__`은 import 목록 선언이라 뺐다. 세 검사기 모두 위반 예시를 잡는지 메타 테스트가 있다.
- 인스턴스 격리는 같은 시드 A·B·새 인스턴스로 "A에만 관측 50개를 넣은 뒤 B = 새 인스턴스"와, 두 Agent의 `decide()`를 번갈아 불러도 따로 돌린 결과와 같은지를 두 정책 모두 확인한다. 빈 통과가 아니도록 A의 다음 행동열이 B와 다른 것(난수를 실제로 썼음)도 단언한다.
- 통합 테스트는 F07 전이라 루프를 직접 돈다. 초안 맵 시드 10개 × 배치 2가지에서 모든 행동이 legal이고 엔진 결과가 SUCCESS·COLLISION_LOST뿐인지, Greedy가 있는 배치에서 탈출이 실제로 일어나는지, 같은 시드면 체크섬 열이 같은지 본다.
- 변형 테스트(정책 코드를 일부러 틀리게 바꿔 테스트가 실패하는지 확인) 31가지가 모두 실패했다: BFS 방향 역순, 부모 덮어쓰기, 동점을 발견 순서·`(x, y)` 순으로, 거리 무시, 시작 칸 passable 요구, rule 1·2 임계값 경계 3가지(`<=`→`<`, `>=`→`>`), max_energy 가드 제거, 점유 칸 통과, 벽 통과, rule 2를 rule 1 앞으로, EXIT에서 COLLECT, 무작위 이동을 legal 전체에서, 무작위 이동을 첫 MOVE로 고정, reason 좌표 `(y,x)`, Random이 후보 7개에서 고름, reset이 난수를 다시 만들지 않음, 시드 무시, Greedy 공유 난수(클래스 속성), 알 수 없는 파라미터 무시, 값 오류를 감싸지 않음, bool·음수 임계값 허용, metadata 사본 안 만듦, metadata 값·키 검사 제거, metadata를 프록시로 되돌림, BFS 확장을 S 먼저로(Greedy 우회 방향), 정책이 resolver import.
- 독립 코드 리뷰(code-reviewer 에이전트, 승인, 차단 0·중간 1·낮음 9)를 반영했다. 리뷰어는 따로 만든 참조 Greedy와 무작위 관측 3,000개 × 파라미터 4가지(12,000 결정)를 비교해 불일치 0, 불법 행동 0을 확인했다. 중간: metadata 프록시의 pickle·deepcopy·asdict 실패(위). 반영한 낮음: metadata 타입 검사, AST 격리 검사의 빈틈(가변 기본 인자, if·try 안 대입, 클래스 속성 대입, `cache`), 다른 Agent 우회 테스트가 N·S 둘 다 허용하던 것을 N 하나로(먼저 발견한 부모 규칙상 정답은 N), `bfs_path` 문서의 시작 칸 예외, `GreedyPolicy.__init__`의 `-> None`, F07 설계에 `policy_params`(입력값)와 `policy.params`(manifest용) 구분 메모. 반영하지 않은 지적은 아래 "알려진 문제"에 적었다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 415 passed (F06 테스트 파일 4개만 돌리면 71 passed)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 41 files already formatted
uv run mypy src                  → Success: no issues found in 20 source files
uv run mypy --strict tests       → Success: no issues found in 21 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 415 passed, uv.lock 변경 없음

# 초안 맵 시드 0~29, greedy,greedy,random 에피소드의 (결정, reason, 체크섬) SHA-256 앞 16자
PYTHONHASHSEED=0·1·999·random, Python 3.14.7  → 모두 71d2c3d8c6cba2bd

# 파일럿: 초안 맵 시드 0~29 × 배치 3가지(GGR, RRR, GGG) = 90 에피소드, 정책+관측+엔진
예외 0, 불법 행동 0, 11,920 Tick, 1.83초(Tick당 약 153µs, 관측 생성 포함)
Greedy 150명: EXTRACTED 32 · EXHAUSTED 117 · TIMED_OUT 1, 평균 점수 11.9(최대 80)
Random 120명: EXTRACTED 2 · EXHAUSTED 118, 평균 점수 0.3(최대 20)
Greedy 결정 규칙 비율: rule5(목표 없음) 86% · rule3 9% · rule1 4% · rule2 1%

# decide() 단독 (시드 42 tick 0 관측)
Greedy 약 34µs, Random 약 0.7µs
```

### 알려진 문제

- Greedy는 기억이 없어 결정의 86%가 "목표 없음 → 무작위 이동"이다. 시드 42 예시처럼 수집품을 5개 모아도 탈출구가 시야에 다시 들어오지 않으면 소진된다. 그래도 파일럿에서 Random과 차이(탈출 21% 대 2%)는 분명해서 F06 설계의 "E01이 정책 차이를 못 보여 줄 위험"은 지금 기준으로는 작다. F12에서 정식 실험으로 다시 확인한다.
- Greedy의 무작위 이동은 Tick마다 새로 고르므로 제자리에서 오가는 일이 많다. 탐색 전략은 F13(Planner) 범위라 손대지 않았다.
- `BfsTree`의 `distance`·`parent`는 내부 dict를 그대로 담는다(frozen dataclass지만 dict는 가변). 정책 안에서만 쓰는 임시 객체라 사본을 만들지 않았다.
- `params`도 `metadata`와 같은 값 타입(`str | int | bool`)이라 float 파라미터를 표현할 수 없다. F13 Utility(가중치)나 F15 LLM(temperature)이 생기기 전에 "파라미터는 정수(가중치는 천분율 등)"로 DD에 고정할지, 별도 `ParamValue` 타입을 둘지, manifest를 float를 거절하는 정규화 직렬화로 쓸지 정한다(리뷰 지적, F08·F13에서 결정).
- `make_policy()`는 생성자의 `TypeError`를 모두 `PolicyConfigError`로 감싼다. 이후 정책 생성자 안의 코딩 버그로 난 `TypeError`도 "파라미터 오류"(종료 코드 2)로 보인다. `from exc`로 원래 traceback이 남아 그대로 두었다(리뷰 낮음, 선택 사항).
- `params`는 부를 때마다 새 일반 dict를 돌려준다. 고쳐도 정책에 영향이 없어 읽기 전용으로 감싸지 않았다.
- 격리 AST 검사는 `setattr(ClassName, ...)`, 다른 모듈의 가변 객체를 import해 고치는 경우까지는 보지 않는다. 행동 테스트(인스턴스 격리, 번갈아 호출)가 결과에 닿는 공유를 잡는다.

### 다음 후보

- F07 에피소드 Runner와 `run` 명령 (#8). F02·F05·F06이 모두 develop에 들어가면 시작할 수 있다. 이 PR이 머지되면 바로 가능하다. 통합 테스트의 루프(`build_all` → agent_id 순 `decide` → `step`)가 Runner의 핵심이고, 정책 시드는 F07 설계대로 `derive_seed(policy_root, "policy", agent_id)`를 쓴다. `PolicyConfigError`를 종료 코드 2로 바꾼다.

## 2026-12-16 F07 에피소드 Runner와 `run` 명령

이슈 #8 · PR #34 · 브랜치 `feature/10_episode-runner` · 설계 `docs/design/F07-episode-runner.md`, DD-12·14·18·24·26·30

### 바뀐 구조

- `src/mas_sandbox/runner/` 새 패키지
  - `episode.py`: `EpisodeRunner`(`step()`, `run()`), `TickFrame`, `AgentDecisionRecord`, `Fallback`, `EpisodeResult`, `AgentResult`, `TickListener`(Protocol), `TEXT_LIMIT = 200`
  - `__init__.py`: 위 이름 다시 내보내기
- `src/mas_sandbox/cli.py`: `run` 하위 명령(`--scenario`, `--config`, `--seed`, `--policies`, `--policy-seed`, `--max-ticks`, `--headless`). 하위 명령 없이 실행하면 지금처럼 도움말과 0(F00에서 "F07에서 다시 정한다"고 남긴 항목. 바꿀 이유가 없어 그대로 두었다).
- 테스트: `tests/unit/test_runner.py`(T-F07-01~03, 준비·리스너·오류 규칙), `tests/integration/test_runner_episodes.py`(T-F07-04·05·08), `tests/unit/test_cli.py`(T-F07-06·07, 실행 중 오류 종료 코드 1), `tests/integration/test_entrypoint.py`(하위 프로세스 `run`).
- 문서: DD-24에 F07 구현에서 더한 규칙, F07 설계의 인터페이스를 구현된 형태와 "리스너 계약"으로 갱신, F08 설계의 `summary.json`이 `EpisodeResult`를 쓴다고 표시.
- PLAN §13 Phase 2 "에피소드 Runner 및 정책 실패 fallback", §14.1 "동일 스냅샷 관측"(F04와 함께)·"잘못된 행동과 정책 예외의 fallback"(F03과 함께), §14.2 "동일 시드·정책·설정은 동일 체크섬"을 체크했다. Phase 2 완료 기준의 "기록이 저장된다"는 F08 뒤에 체크한다.

### 결정과 이유

- Tick 순서는 설계 그대로다: `build_all()`로 ACTIVE Agent 관측을 전부 만든 뒤 `decide()`를 agent_id 순으로 부르고, `engine.step()` → 리스너 `on_tick` → 상태 갱신. 상태 갱신을 리스너 뒤에 두어 `on_tick` 안에서 `runner.state`는 Tick 시작 상태이고, 리스너가 실패하면 그 Tick은 반영되지 않는다(기록기의 마지막 줄과 Runner 상태가 같은 Tick에 머문다).
- 엔진은 `engine.step(...)`처럼 모듈 속성으로 부른다. F08 T-F08-02와 F09 T-F09-06이 `mas_sandbox.core.engine.step`을 바꿔 끼워 실패를 만들기 때문이다. `from ... import step`으로 바꾸면 그 테스트 방식이 조용히 무력해지므로 변형 테스트로 확인했다.
- 리스너 호출 시점(설계 "리스너 계약"): `on_start`는 첫 `step()`에서 한 번이라 `run()` 없이 `step()`만 부르는 Viewer(F11)도 같은 순서를 받는다. `on_start`가 실패한 리스너 자신에게는 `on_error`를 부르지 않고 앞서 시작한 리스너에만 알린다. 시작하지 못한 기록기가 이미 있던 디렉터리에 실패 기록을 쓰면 T-F08-03("기존 파일 내용 그대로")을 어기기 때문이다. `on_end` 예외도 `on_error`로 알리지 않는다(이미 `on_end`를 받은 리스너가 실패 알림을 또 받으면 상태가 둘이 된다). 대신 나머지 리스너의 `on_end`는 모두 부른다. 관측 생성·엔진·`on_tick` 예외는 `KeyboardInterrupt`까지 모든 리스너에 알린 뒤 다시 던진다(Ctrl-C로 끊은 실행도 실패로 기록되게). 한 리스너의 `on_error`가 실패해도 나머지에 알리고 원래 예외에 note로 남긴다. 실패한 Runner는 `step()`이 `RuntimeError`다.
- fallback(DD-24): `Exception`은 POLICY_ERROR, `PolicyDecision`이 아니거나 `action`이 `Action`이 아니면 BAD_RETURN. 여기에 `reason_summary`가 `str`·`None`이 아니어도 BAD_RETURN을 더했다(F08이 문자열로 기록하므로 기록 단계에서 깨지기 전에 거른다). 정책 코드가 만든 예외의 `__str__`, 반환값의 `__repr__`이 예외를 내도 Runner는 멈추지 않는다(`reprlib`, 메시지 읽기 실패 시 대체 문자열). fallback이면 `requested`·`reason_summary`는 `None`, `metadata`는 `{}`이고 엔진에는 WAIT이 들어간다.
- `metadata`는 기록할 때 다시 검사하고 복사한다(`check_metadata()`). `PolicyDecision`이 생성 시 검사·복사하지만, 정책이 같은 결정 객체를 Tick마다 다시 쓰며 그 dict를 고치면 앞 Tick 기록이 따라 바뀌고(테스트로 재현), 검사를 통과하지 못할 값도 넣을 수 있다(리뷰 중간 1).
- `EpisodeResult`에 설계에 없던 `checksums`(Tick별 체크섬 열)와 Agent별 `energy`·`survival_ticks`를 더했다. T-F07-04와 F11 T-F11-01이 체크섬 열을 비교하고, F08 `summary.json`의 `agents[].survival_ticks`를 Runner가 이미 세고 있어서다. `state`·`done`·`result`는 읽기 전용 속성이다.
- `policy_params`는 정책 id별이다(`{"greedy": {"low_energy": 25}}`). 등록되지 않은 id는 `PolicyConfigError`이고, 등록됐지만 이 lineup에 없는 정책의 파라미터는 만들지 않으므로 검사하지 않는다. F09 실험에서 lineup 여러 개가 같은 파라미터 설정을 나눠 쓰기 때문이다.
- CLI: `--scenario ID`는 현재 디렉터리의 `configs/<ID>.toml`이다(설치된 패키지 안이 아니라 저장소의 `configs/`를 쓰므로). ID는 `configs/*.toml`의 실제 파일 이름과 정확히 같아야 한다. `path.is_file()`로 보면 `../configs/resource_race`가 실제 파일로 풀리고, macOS(대소문자 무시 파일 시스템)에서는 `RESOURCE_RACE`도 통과해 Linux와 결과가 갈린다(둘 다 변형 테스트로 확인). `--config`와 함께 주면 설정의 `scenario.name`과 같아야 한다. 시드와 `--max-ticks`는 ASCII 십진 숫자 19자리 이하만 받는다(`int()`는 `+1`, `1_0`, 공백, 전각 숫자를 받고, 4300자리를 넘으면 argparse 내부 메시지로 실패한다). `--max-ticks`의 허용 범위(1~10000)는 설정 검증이 키·값과 함께 알려 준다. 입력 오류는 argparse가 잡는 것(정수 아님·범위 밖 시드, 모르는 옵션)은 argparse 형식으로, 설정·정책·정책 수 오류는 `mas_sandbox run: 오류: ...`로 stderr에 쓰고 둘 다 종료 코드 2다. 준비 코드의 그 밖의 예외(정책 `reset()` 버그 등)와 실행 중 예외는 종료 코드 1이다. 정책이 `SystemExit(0)`을 던지면 BaseException이라 fallback 대상이 아니지만, 종료 코드 0(성공)으로 끝나지 않게 CLI가 1로 바꾼다.
- T-F07-01은 `core.observation.build_observation`을 감싸 "관측 생성"과 "decide" 사건을 한 로그에 남기고, Tick마다 관측 3개가 decide보다 먼저인지와 decide 순서가 agent_id 순인지 본다. 가짜 정책은 decide 때 `runner.state`(Tick 시작 상태)와 보이는 Agent 위치를 비교한다. 시야 반경 5의 7×5 맵이라 세 Agent가 늘 서로 보이고(비교 60번 이상 단언), 이동 행동을 골라 Tick마다 위치가 바뀐다.
- 가짜 정책은 Runner 모듈의 `make_policy`를 바꿔 끼워 넣는다. 등록표는 읽기 전용이고, 테스트를 위해 공개 인터페이스에 팩토리 인자를 더하지 않았다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 492 passed (F07 관련 4개 파일만 돌리면 83 passed)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 45 files already formatted
uv run mypy src                  → Success: no issues found in 22 source files
uv run mypy --strict tests       → Success: no issues found in 23 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 492 passed, uv.lock 변경 없음

# T-F07-06
uv run python -m mas_sandbox run --scenario resource_race --seed 42 --policies random,greedy,greedy
                                 → 종료 코드 0, Tick 140 ALL_INACTIVE,
                                   최종 체크섬 f0a1d14e42ffcefbe8e2b5a8d5bfd59ad2c30559ed47647652db78ba74c12702
                                   (F06 README 예시의 손으로 짠 반복문과 같은 결과: 인벤토리 0·5·4)

# T-F07-08 성능 (energy.initial = energy.max = 1000, max_ticks 200, 시드 42, 10회)
random,random,random             → 200 Tick, 중앙값 21.4~22.1ms, 최대 26.9ms (PLAN §14.3 목표 1초)
greedy,greedy,greedy             → 200 Tick, 중앙값 39.0~39.8ms, 최대 39.8ms
(리뷰 반영 전후 두 번 측정한 범위. 반환값 재검사를 더한 뒤에도 차이는 1ms 안이다)

# T-F07-05 범위 파일럿: 기본 설정, 시드 1000~1029 × RRR·GGG·RGG = 90 에피소드
예외 0, 12,096 Tick, 2.03초(Tick당 약 168µs, 관측·정책·엔진·기록 포함)
Greedy 150명: EXTRACTED 15 · EXHAUSTED 135, 평균 점수 5.3(최대 80)
Random 120명: EXTRACTED 1 · EXHAUSTED 119, 평균 점수 0.2(최대 20)
```

- 변형 테스트(Runner·CLI 코드를 일부러 틀리게 바꿔 테스트가 실패하는지 확인) 42가지가 모두 실패했다(리뷰 반영 후 최종 코드 기준, 바이트코드 없이): 관측 생성과 decide를 번갈아 하기, agent_03 하나만 이전 Tick 상태로 관측(리뷰어가 만든 변형), decide 역순, `BaseException`까지 fallback으로 삼키기, reason·detail 자르기 제거, metadata 재검사·복사 제거, action·reason 타입 검사 제거, Action 다시 만들기 제거, 반환값 검사 중 예외 처리 제거, 메모리 주소 지우기 제거, 판단 시간에 검사 시간 포함, 정책 시드에 `--seed` 사용·라벨 누락, `on_error`의 `last_tick` + 1, `on_start` 실패를 모든 리스너에 알림·아무에게도 안 알림, `on_end` 첫 실패에서 멈춤, 리스너보다 먼저 상태 갱신, `engine.step`을 import한 이름으로 호출, 실패 후 계속 진행 허용, 재진입 방지 제거, `on_error` 실패가 원래 예외를 가림, 비활성 Agent까지 생존 Tick 증가, `on_end` 누락, fallback이 WAIT 아닌 행동 제출, 점수 가중치 무시, `policy_params` 무시, 알 수 없는 `policy_params` 정책 허용, 정책 수 검사 제거, metadata int 범위 검사 제거, CLI 숫자를 `int()`로 해석, 자릿수 검사 제거, `--max-ticks`를 `type=int`로, 시나리오를 `is_file()`로 확인, `SystemExit`을 잡지 않음, 준비 중 예외를 종료 코드로 바꾸지 않음, `--max-ticks`·`--policy-seed` 무시, `--scenario`·`--config` 이름 검사 제거, 실행 중 오류를 종료 코드 2로.
- 변형 테스트 중 겪은 일: 처음 돌렸을 때 원래 코드로 되돌린 뒤에도 `test_run_failure_during_episode_exits_one`이 실패했다. 변형 `return 1` → `return 2`가 파일 크기를 바꾸지 않고 같은 초 안에 원복되어, `__pycache__`의 `.pyc`(소스 mtime 초 단위·크기로 무효화)가 변형된 바이트코드를 계속 썼다. 캐시를 지우고 `PYTHONDONTWRITEBYTECODE=1`로 다시 돌려 같은 결과를 확인했다. 앞으로 변형 테스트는 바이트코드를 쓰지 않고 돌린다.

- 독립 코드 리뷰(code-reviewer 에이전트, 의견만, 차단 0·중간 2·낮음 16)를 반영했다.
  - 중간 1: `PolicyDecision`은 만들 때 metadata를 검사하지만 dict 자체는 가변이라, 정책이 그 뒤에 float·`object()`를 넣으면 fallback 없이 기록에 들어가 F08의 정규화 JSON에서 에피소드가 실패한다(리뷰어 재현). 검사를 `policies.base.check_metadata()`로 빼서 생성자와 Runner가 같이 쓰고, Runner가 기록할 때 다시 검사해 `BAD_RETURN`으로 만든다. int는 64비트 범위로 제한했다(`10**5000`은 `json.dumps`가 거절).
  - 중간 2: T-F07-01이 `decide()` 안에서 assert했는데, `AssertionError`도 `Exception`이라 Runner가 POLICY_ERROR로 삼켰다. Agent 하나의 관측만 이전 Tick 상태로 만든 변형으로도 테스트가 통과했다(리뷰어 재현). 어긋남을 목록에 모아 `run()` 뒤에 단언하고 fallback이 없었는지도 본다. 이 테스트를 근거로 PLAN §14.1 "동일 스냅샷"을 체크하므로 중요한 수정이다. F07 첫 구현 때 내가 쓴 다른 테스트(탈출 시나리오)도 같은 원인으로 처음에 이상하게 실패했다: 가짜 정책이 `observation.self_position`(메서드)을 호출하지 않고 넘겨 예외가 났는데, fallback이 WAIT으로 바꿔 "Agent가 움직이지 않음"으로만 보였다. fallback은 정책 버그를 조용한 행동 변화로 바꾼다. 가짜 정책 테스트는 fallback이 없었는지 함께 단언한다.
  - 반영한 낮음: 리스너가 여럿일 때 `on_start` 실패 시 앞서 시작한 리스너에 `on_error`로 알림, `on_end` 실패 시에도 나머지 `on_end` 호출, 리스너 안의 `step()` 재진입 거절, `Fallback.detail`의 메모리 주소 제거(F08 T-F08-05 바이트 비교 대비), 생성자 검사를 우회한 Action·속성 접근이 예외를 내는 결정도 BAD_RETURN, 판단 시간을 `decide()`만으로, 정책의 `SystemExit(0)`을 종료 코드 1로, `--max-ticks` 엄격 해석, 시나리오 이름 정확 일치, 아주 긴 시드의 메시지, 준비 중 예외의 종료 코드 구분, 정책 수 오류 메시지가 문자열 아닌 항목에서 깨지던 것, 빠진 테스트들. `last_tick`이 일부 리스너가 이미 받은 Tick보다 하나 작을 수 있다는 지적(L3)은 리스너 계약에 적었다.

### 알려진 문제

- 시작 실패와 실행 실패를 CLI가 구분할 방법이 없다(리뷰 L14). F08 T-F08-03은 run 디렉터리가 이미 있으면 종료 코드 2를 원하는데, 지금은 `on_start`의 `FileExistsError`가 `runner.run()` 안에서 나서 종료 코드 1이 된다. F08에서 기록기가 디렉터리를 만드는 시점을 정하면서 Runner에 멱등 `start()`를 더하거나(CLI가 입력 오류 구간에서 부름), 시작 실패를 별도 예외로 감싼다.
- metadata의 문자열 값 길이와 키 수에는 한도가 없다(리뷰 L6의 일부). 기록이 커질 수는 있지만 기록 단계에서 깨지지는 않는다. LLM 정책(F15)이 큰 텍스트를 metadata에 넣기 시작하면 그때 한도를 정한다.
- `--scenario`는 현재 디렉터리의 `configs/`를 본다. 저장소 밖에서 실행하면 "configs에 설정 없음"으로 종료 코드 2이고 `--config`로 경로를 줘야 한다.
- `policy_params`에서 이 lineup에 없는 정책의 파라미터 오타는 잡히지 않는다(실험의 lineup들이 설정을 나눠 쓰기 때문). F09에서 실험 설정을 읽을 때 lineup 전체에 대해 한 번 검사하면 된다.
- F06에서 남긴 `params`의 float 표현 문제, `make_policy()`의 `TypeError` 감싸기는 그대로다.

### 다음 후보

- F08 실행 기록 (#9). F07에만 의존하므로 이 PR이 develop에 머지되면 시작할 수 있다. 위 `start()` 문제를 함께 정하고, `on_start`에서 `runner.spec`·`state`·`public_rules`·`policies`(manifest의 `lineup[].params`는 `policies[id].params`)를, `on_end`에서 `EpisodeResult.agents`(`survival_ticks` 포함)를 쓰면 된다.
- F11 관찰 Viewer (#12)는 F10까지 필요하다. Runner 쪽 준비(`step()`만으로 같은 체크섬 열과 리스너 순서)는 테스트로 확인해 두었다.

## 2026-12-16 F08 실행 기록

이슈 #9 · PR #36 · 브랜치 `feature/11_run-recorder` · 설계 `docs/design/F08-run-recorder.md`, DD-13·20·22

### 바뀐 구조

- `src/mas_sandbox/telemetry/` 새 패키지
  - `schema.py`: `SCHEMA_VERSION = 1`, `spec_to_dict`, `initial_state_to_dict`, `agent_to_dict`, `event_to_dict`, `completed_summary`, `failed_summary`, `error_to_dict`, `dumps_line`(events 한 줄), `dumps_document`(나머지 파일)
  - `recorder.py`: `RunRecorder`(TickListener), `make_run_id`, `git_revision`
  - `__init__.py`: `SCHEMA_VERSION`, `RunRecorder`, `make_run_id` 다시 내보내기
- `src/mas_sandbox/runner/episode.py`: `EpisodeRunner.start()`(리스너 `on_start`만 부르는 멱등 메서드). F07 알려진 문제 "시작 실패와 실행 실패를 CLI가 구분할 방법이 없다"를 이것으로 풀었다.
- `src/mas_sandbox/cli.py`: `run`에 `--out DIR`(기본 `runs`), `--no-record`, `--record-observations/--no-record-observations`(기본 켜짐). 기본으로 기록하고, 정상 종료면 stdout 마지막 줄에 `기록 <경로>`, 실행 실패면 stderr에 `mas_sandbox run: 기록 <경로>`를 쓴다.
- 테스트: `tests/unit/test_recorder.py`(T-F08-01~04·06, 기록기 계약, run_id·git 정보), `tests/integration/test_recorder_determinism.py`(T-F08-05, 기록만으로 엔진을 다시 돌려 체크섬 일치), `tests/unit/test_runner.py`(`start()`), `tests/unit/test_cli.py`·`tests/integration/test_entrypoint.py`(기록 위치를 임시 폴더로 돌려 저장소에 `runs/`를 남기지 않게).
- 문서: F08 설계의 인터페이스를 구현된 형태와 형식 세부로 갱신, DD-22에 종료 코드 규칙, F07 설계의 인터페이스·리스너 계약에 `start()`. PLAN §13 Phase 2 "JSONL 이벤트 및 JSON 요약 저장"을 체크했다. Phase 2 완료 기준의 "기록이 저장된다"도 충족했다(아래 90 에피소드 확인). 이 문장은 체크박스가 아니라 PLAN은 고치지 않았다. 같은 완료 기준의 나머지는 F07(T-F07-04·05)에서 확인했다.

### 결정과 이유

- 디렉터리 충돌의 종료 코드(F07에서 넘어온 문제): Runner에 `start()`를 더하고 CLI가 Tick 진행 전에 따로 부른다. `FileExistsError`만 종료 코드 2(DD-22), 그 밖의 시작 실패(권한, `--out`이 파일 등)는 1이다. 디스크 가득 참 같은 실행 환경 문제를 입력 오류로 부르지 않으려고 좁게 잡았다. 시작 실패를 별도 예외로 감싸는 방법(F07이 적은 다른 안)보다 Runner 계약이 단순하다. 입력 오류(정책 수·설정)는 Runner를 만드는 단계에서 끝나므로 디렉터리가 생기지 않는다.
- `on_start`는 manifest·초기 상태 내용을 모두 계산한 뒤에 디렉터리를 만든다. 준비 중 예외로 빈 디렉터리가 남지 않는다. 시작하지 못한 기록기는 `on_error`를 받지 않으므로(F07 리스너 계약) 이미 있던 디렉터리는 그대로다.
- 파일 쓰기 순서: 끝날 때 events를 닫고 summary를 쓴 뒤 manifest를 마지막에 바꾼다. manifest·summary는 `<이름>.tmp`에 쓴 뒤 `os.replace`. manifest status가 `completed`·`failed`면 나머지 파일도 끝난 상태라는 뜻이 된다.
- 모든 파일은 `ensure_ascii=True` ASCII JSON이다. 정책이 낸 `reason_summary`·`metadata` 문자열에 짝 없는 서로게이트가 있으면 UTF-8 쓰기에서 `UnicodeEncodeError`가 나 기록기가 멈추는데, 이스케이프하면 그런 일이 없다(테스트에 `\ud800` 포함). events는 공백 없는 한 줄, 나머지는 들여쓰기 2칸이다.
- `metadata`는 키 순으로 정렬해 쓴다. 정책이 dict를 만든 순서(집합 순회 등)가 기록 바이트에 닿지 않게 하려는 것이다. 나머지 키 순서는 설계 문서 순서 그대로다.
- 실패한 실행의 `summary.json`은 `{schema_version, status, error, last_tick}`만 갖는다. 끝나지 않은 에피소드에는 종료 이유·최종 체크섬·점수가 없어서 `null`로 채우지 않았다. `error`는 `{type, message}`이고 manifest `error`에도 같은 값을 넣는다. 메시지를 만드는 `__str__`이 예외를 내도 기록은 남긴다.
- `git_commit`·`git_dirty`: 엔진 코드(`mas_sandbox` 패키지 위치)의 저장소를 본다. 현재 디렉터리를 보면 다른 저장소 안에서 실행했을 때 엉뚱한 commit이 남는다. `--no-optional-locks`로 사용자의 git 작업과 index 잠금을 다투지 않는다. dirty는 추적 중인 파일의 변경과 추적하지 않는 새 파일을 모두 센다. 처음에는 `--untracked-files=no`(`git describe --dirty`와 같은 기준)로 했으나, 커밋하지 않은 새 모듈로 돌린 실행이 깨끗하다고 남는다는 리뷰 지적을 받아 바꿨다. 무시된 `runs/`·`.venv/`는 어느 쪽이든 보이지 않는다. 프로세스에서 한 번만 묻는다(`functools.cache`). 실험(F09)에서 에피소드마다 하위 프로세스 두 개를 띄우지 않으려는 것이고, 실행 중인 코드는 import한 시점의 것이라 첫 조회가 오히려 더 가깝다.
- `created_at`은 초 단위 UTC(`2026-12-16T03:04:05+00:00`)이고 CLI가 run_id를 만든 시각을 그대로 넘긴다. 둘이 서로 다른 순간을 가리키지 않게 하려는 것이다.
- `make_run_id`는 시간대 없는 `datetime`을 거절하고(로컬 시각이 UTC로 잘못 기록되지 않게), 시나리오 이름은 `[a-z0-9_]+`만 받는다(경로 구분자나 `..`가 디렉터리 이름에 들어가지 않게).
- F06에서 넘어온 `params` float 문제: 지금 값 타입은 `str | int | bool`이라 manifest에 그대로 쓴다. float 파라미터를 들일지는 F13에서 정한다. `allow_nan=False`라 NaN·inf는 쓰기에서 막힌다.
- 기존 CLI 테스트는 `cli.DEFAULT_OUT`을 `tmp_path/runs`로 바꿔 돌린다. 기본값(기록 켜짐)을 그대로 지나가면서 저장소에 `runs/`를 남기지 않고, 같은 초에 두 테스트가 같은 run_id로 부딪히지도 않는다.
- 실패 기록의 events 줄 수 = `summary.last_tick`(리뷰 중간 2): events를 바이너리로 열고 Tick마다 flush를 마친 바이트 수를 기억해 두었다가 `on_error`에서 `last_tick`까지로 자른다. 뒤 리스너가 같은 Tick에서 실패한 경우, 쓰기와 flush 사이의 Ctrl-C, 디스크가 차서 반쯤 쓴 줄을 한 가지 장치로 처리한다. 실패 경로에서는 닫기 예외를 삼키고 실패 기록을 먼저 남기고, 정상 종료에서는 닫기가 실패하면 `completed`로 표시하지 않는다.
- 시작 파일 쓰기 실패(리뷰 낮음 3): `on_start`가 디렉터리를 만든 뒤 manifest·초기 상태 쓰기에서 실패하면 그 디렉터리를 지운다. `exist_ok=False`로 방금 만든 것이라 다른 내용이 없다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 532 passed (F07 492개에서 40개 늘었다)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 50 files already formatted
uv run mypy src                  → Success: no issues found in 25 source files
uv run mypy --strict tests       → Success: no issues found in 25 source files
기록·Runner·CLI 테스트를 -W error::ResourceWarning로 → 통과(파일 핸들 누수 없음)

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" ...
                                 → Python 3.14.7, 532 passed, uv.lock 변경 없음

# 기록 예시
uv run python -m mas_sandbox run --scenario resource_race --seed 42 --policies random,greedy,greedy --out <임시>
                                 → 종료 코드 0, 최종 체크섬 f0a1d14e…(F07과 같다), 파일 4개, events 140줄
같은 명령을 1초 안에 다시       → 종료 코드 2 "기록 디렉터리가 이미 있다" (DD-22)

# 기록 비용 (시드 42 RGG, 140 Tick, 10회 중앙값)
기록 없음 22.8ms · 관측 없이 기록 26.9ms(256KiB) · 관측 포함 31.7ms(692KiB)
(관측 없이 기록의 최대 55.6ms는 첫 실행의 git 조회 두 번. 프로세스당 한 번이다)

# 30개 시드 × RRR·GGG·RGG = 90 에피소드를 관측 없이 기록하고, 각 기록의 initial_state.json과
# submitted_action만으로 engine.step을 다시 돌려 모든 Tick 체크섬 비교
예외 0, 12,096 Tick(F07 파일럿과 같다), 모든 체크섬 일치, 기록·검증 합계 2.94초, 기록 22.3MiB
```

- 변형 테스트(기록·CLI·Runner 코드를 일부러 틀리게 바꿔 테스트가 실패하는지 확인, 바이트코드 없이) 37가지 중 36가지가 실패했다: 디렉터리 덮어쓰기 허용, flush 제거, `last_tick` + 1, 종료 시 manifest status 갱신 누락, 끝난 기록에 다시 쓰기, `created_at` 주입 무시, lineup params를 입력값으로, run_id에 UTC 변환 누락, 시나리오 이름 검사 제거, 임시 파일 교체 누락, manifest에 환경 변수 넣기, git 실패 시 예외, `submitted_action`에 적용 행동 쓰기, `requested_action`에 제출 행동 쓰기, 관측 옵션 무시, metadata 정렬 제거, `ensure_ascii` 끄기, 격자의 탈출구를 빈 칸으로, 초기 체크섬 자리에 static_hash, 실패 요약의 `last_tick` 누락, `collected` 누락, `resource_changes` 비우기, `survival_ticks` 자리에 인벤토리, 충돌을 종료 코드 1로, CLI의 `start()` 생략, 관측 기록 기본 꺼짐, `--no-record` 무시, run_id와 `created_at` 시각 따로, 기록 위치 출력 누락, `start()` 멱등 제거, `start()` 재진입 가드 제거, 실패 시 events 자르기 제거, 자르기 기준 `last_tick + 1`, 실패 경로에서 닫기 예외를 그대로 냄, 시작 실패 시 디렉터리 지우기 제거, 실패 후 `start()` 허용. 남은 하나("Tick 줄 끝 위치를 flush 전에 기억")는 동작이 같은 변형이다. Runner의 `last_tick`은 항상 완전히 쓴 Tick 수 이하라 마지막 항목이 쓰이지 않는다.
- 처음 31가지 중 `created_at` 주입 무시가 살아남아 CLI 테스트에 run_id·`created_at` 비교를 더했다. `submitted_action`에 적용 행동을 쓰는 변형은 "기록만으로 엔진을 다시 돌려 체크섬 일치" 테스트를 통과한다(실패한 행동은 WAIT으로 적용되므로 결과 상태가 같다). 이 테스트만으로는 F10이 충돌 해소를 검증하는 데 필요한 필드를 지키지 못해서, 맵 밖으로 나가려는 정책으로 두 필드가 갈리는 사례를 따로 검사한다. 새 테스트를 빼고 이 변형을 돌려 60개가 통과하는 것을 확인했다.

- 독립 코드 리뷰(code-reviewer 에이전트, 의견만, 차단 0·중간 2·낮음 5)를 반영했다.
  - 중간 1: `start()`를 따로 부르면 `_in_step`이 거짓인 채로 `on_start`를 불러, `on_start` 안의 `step()`이 막히지 않았다(리뷰어 재현: 뒤 리스너가 `on_start`보다 `on_tick`을 먼저 받음). `start()`도 재진입 가드를 세운 채 `on_start`를 부르게 고치고, `start()`·`step()` 두 경로 모두 테스트한다.
  - 중간 2: 쓰기와 flush 사이 Ctrl-C면 events N+1줄·`last_tick` N, 디스크가 차면 반쯤 쓴 줄이 남고 닫기 실패로 summary·manifest를 못 썼다(리뷰어 재현). 위 "실패 기록의 events 줄 수" 결정으로 고쳤고, 세 경우(Ctrl-C, 반쯤 쓴 줄, flush·닫기 모두 실패)와 뒤 리스너 실패를 테스트한다.
  - 낮음 3(시작 쓰기 실패 시 표시 없는 디렉터리), 4(manifest가 `running`일 수 있는데 CLI가 "실패 기록"이라 안내 → `기록 <경로>`로), 5(`git_dirty`가 추적 안 된 새 모듈을 놓침)를 반영했다.
  - 낮음 6(`--out`이 파일이거나 권한이 없으면 종료 코드 1)은 DD-22에 적은 대로 두었다. 디스크 가득 참 같은 실행 환경 문제와 같은 1로 묶는 편이 단순하다. 바꾸려면 DD-22를 먼저 고친다.
  - 낮음 7: T-F08-06의 환경 변수 검사는 지금은 환경 변수를 읽는 코드가 없어 늘 통과한다. 회귀 방지용으로 둔다(변형 "manifest에 환경 변수 넣기"는 잡는다).

### 알려진 문제

- 기록은 flush만 하고 fsync는 하지 않는다. 프로세스가 죽는 경우는 막지만 전원 차단은 막지 못한다(설계 "위험·미결정").
- 같은 명령을 1초 안에 두 번 실행하면 두 번째는 종료 코드 2다(run_id가 초 단위, DD-22의 의도). 연달아 돌리려면 `--out`을 다르게 준다.
- 관측을 기록하면 140 Tick 에피소드 하나가 약 690KiB다. F09 실험은 관측을 끄는 것이 기본이다(DD-20).
- 정상 종료(`on_end`)에서 summary·manifest 쓰기가 실패하면 manifest는 `running`으로 남는다. events는 끝까지 있으므로 F10이 `running`인데 summary가 없는 기록을 "중단된 실행"으로 읽으면 된다(DD-23).
- `--out`이 파일이거나 쓸 권한이 없으면 종료 코드 1이다(위 리뷰 낮음 6).
- F07의 `policy_params` 오타 미검출, F06의 `make_policy()` `TypeError` 감싸기, `params` float 표현(F13에서 결정)은 그대로다.

### 다음 후보

- F09 지표와 반복 실험 (#10)과 F10 리플레이와 체크섬 검증 (#11). 둘 다 F08에만 의존하므로 이 PR이 develop에 머지되면 어느 쪽이든 시작할 수 있다. 번호 순서상 F09가 먼저다.
  - F09: `summary.json`에 `metrics` 블록을 더할 때 `telemetry/schema.py`의 `completed_summary()`를 넓히고 `SCHEMA_VERSION`을 올릴지 정한다. 실험 디렉터리(`runs/exp_<name>_<시각>/episodes/<lineup_id>-r<rotation>-s<seed>/`)는 `RunRecorder(run_dir=...)`를 그대로 쓰면 된다(`make_run_id`는 단일 실행용). `git_revision()`은 프로세스당 한 번이라 에피소드마다 하위 프로세스가 늘지 않는다.
  - F10: `tests/integration/test_recorder_determinism.py`의 `_spec()`·`_state()`가 기록에서 `WorldSpec`·`WorldState`를 다시 만드는 최소 형태다. F10의 `load_run()`은 여기에 DD-23 검사(키·int 타입 엄격 확인, `Rules`·`PublicRules`의 `from_dict()`)를 더하면 된다.

## 2026-12-16 F09 지표와 반복 실험

이슈 #10 · PR #38 · 브랜치 `feature/12_metrics-experiment` · 설계 `docs/design/F09-metrics-experiment.md`, DD-02·06·19·20·22·29

### 바뀐 구조

- `src/mas_sandbox/telemetry/metrics.py` 새 모듈: `agent_metrics`, `episode_values`(쌍 비교용 `Fraction`), `episode_metrics`, `compute_metrics`(`summary.json`의 `metrics` 블록), `weights_from_manifest`, 지표 이름 목록(`AGENT_METRICS`, `EPISODE_METRICS`, `PAIRED_METRICS`, `LATENCY_METRICS`, `INVALID_OUTCOMES`)
- `src/mas_sandbox/telemetry/schema.py`·`recorder.py`: `completed_summary(result, events, weights)`가 `metrics`를 넣는다. 기록기는 쓴 events 줄을 관측을 뺀 채 메모리에 두었다가 `on_end`에서 계산한다. `dumps_document`·`_write_document`는 float이 들어간 문서를 받도록 인자 타입을 `object`로 넓혔다(`JsonValue`는 체크섬용이라 float이 없다).
- `src/mas_sandbox/runner/experiment.py` 새 모듈: 설정 로더(`load_experiment_config`), `seat_rotations`, `plan_episodes`, `ExperimentRun`(`start()`·`run()`), `run_experiment`, `write_aggregates`, `paired_stats`, `sign_test_p`, `make_experiment_id`. `runner/__init__`에서는 다시 내보내지 않는다(telemetry가 runner를 import해서 순환이 된다).
- `src/mas_sandbox/cli.py`: `experiment --config PATH [--dry-run] [--out DIR]`. 시나리오 ID를 푸는 코드는 `scenarios/config.py`의 `scenario_config_path()`로 옮겨 `run`과 같이 쓴다.
- `configs/experiments/baseline.toml`: 시드 1000~1029 × RRR·GGG·RGG(회전 3) = 150 에피소드, RRR vs GGG 비교.
- 테스트: `tests/unit/test_metrics.py`(T-F09-01, 지표 정의 세부, 기록기 `metrics`와 파일 재계산 일치), `tests/unit/test_experiment.py`(T-F09-02·03·07, dry-run), `tests/integration/test_experiment_runs.py`(T-F09-04·05·06, 부분 회전 실패, 디렉터리 충돌, 중단). F08 테스트 둘(`summary.json` 비교)은 `metrics`와 판단 시간 지표를 반영해 고쳤다.
- 문서: F09 설계의 인터페이스를 구현된 형태와 형식 세부로 갱신, DD-22·DD-29에 F09 구현 내용. PLAN §13 Phase 2 "`resource_race` 시나리오 점수 계산"·"기본 반복 실험 및 CSV 집계", §14.2 "탈출 성공한 Agent의 수집품만 확정 점수에 반영된다"를 체크했다(F02와 함께). 이로써 Phase 2 체크박스가 모두 찼다.

### 결정과 이유

- 쌍 비교 값은 분수(`Fraction`)로 계산한다. 탈출률(1/3, 2/3)을 float으로 회전 평균 내면 수학적으로 같은 값끼리도 끝자리가 달라질 수 있어, "b가 같은 시드 수"(부호 검정에서 빼는 동률)가 흔들린다. 그래서 `summary.json`의 float 대신 Agent 상태·인벤토리·점수에서 다시 계산한 정확한 값을 쓰고, 파일에 쓸 때만 float으로 바꾼다.
- 한쪽이라도 그 시드의 회전 중 실패한 에피소드가 있으면 그 시드를 짝에서 뺀다. 남은 회전만으로 평균 내면 좌석 효과를 줄이려는 회전의 뜻이 깨진다.
- `summary.json`에 `metrics`를 넣으면서 `SCHEMA_VERSION`은 올리지 않았다. 있던 필드의 뜻은 그대로이고 F09 전 기록에는 `metrics`가 없을 뿐이다. 올리면 아직 없는 F10 리더가 F08 기록 전체를 버전 불일치로 거절하게 된다.
- 기록기가 events 줄을 메모리에 들고 있다가 지표를 계산한다(파일을 다시 읽지 않는다). 관측은 빼고 둔다. 줄 dict는 파일에 쓴 것과 같은 함수(`event_to_dict`)로 만든 것이라, 파일에서 읽어 다시 계산한 값과 판단 시간까지 같다(테스트로 확인).
- 집계는 저장된 `summary.json`을 다시 읽어서 한다. CSV가 디스크의 기록과 어긋날 수 없고, 나중에 기록 디렉터리만으로 다시 집계하는 기능을 붙이기 쉽다.
- 설계에 없던 `episodes.csv`(에피소드 한 줄)를 더했다. 분석 단위가 에피소드 값이라 `paired.csv`를 손으로 검증하려면 이 표가 필요하다. 실패한 에피소드도 status와 함께 들어간다.
- `summary_by_policy.csv`는 긴 형식(lineup × 정책 × 지표 한 줄)이다. 숫자 지표 14개 × 통계 6개를 열로 펴면 84열이다. T-F09-05의 "latency 열"은 이 파일에서는 latency 지표 행이다.
- 에피소드 순서는 lineup → 시드 → 회전이다. 같은 시드의 회전이 이어진다(DD-29). 실험이 중간에 멈췄을 때 쌍이 덜 맞는 단점은 있지만, 지금은 이어서 돌리는 기능이 없고 150 에피소드가 4초라 다시 돌리면 된다.
- 에피소드의 `Exception`만 격리한다. `KeyboardInterrupt`·`SystemExit`는 manifest를 `aborted`로 바꾼 뒤 다시 던진다(Ctrl-C로 실험 전체를 멈출 수 있어야 한다). CLI는 `SystemExit`을 종료 코드 1로 바꾼다(F07 `run`과 같다).
- 비교 지표는 숫자 에피소드 지표 4개(`extraction_rate`, `total_secured_loot`, `team_score`, `ticks_run`)만 받는다. Agent 지표는 한 에피소드 안에서 독립이 아니라 쌍 비교 단위로 쓰지 않는다.
- 실험 설정에 정책 파라미터(`policy_params`)는 넣지 않았다. F09 설계에 없고 F12에도 필요 없다. F13에서 파라미터가 있는 정책이 생기면 그때 `[policy_params.<id>]`를 더하고 lineup 전체에 대해 한 번 검사한다(F07 알려진 문제).
- 리뷰 반영(아래): 대소문자만 다른 lineup id는 중복, 실험 이름·lineup id는 64자 이하, 같은 비교 두 번은 오류. 기록기는 지표 계산이 실패하면 스스로 실패 기록을 쓴다. 실험이 멈출 때 진행 중이던 에피소드는 `aborted`, `start()` 실패 시 실험 디렉터리를 지우고, `run()`은 한 번만 된다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 602 passed (F08 532개에서 70개 늘었다)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 56 files already formatted
uv run mypy src                  → Success: no issues found in 27 source files
uv run mypy --strict tests       → Success: no issues found in 29 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 602 passed, uv.lock 변경 없음

# 기본 실험(30개 시드 × RRR·GGG·RGG = 150 에피소드)
uv run python -m mas_sandbox experiment --config configs/experiments/baseline.toml --dry-run
                                 → 에피소드 150개 (RRR 30 · GGG 30 · RGG 90)
uv run python -m mas_sandbox experiment --config configs/experiments/baseline.toml --out <임시>
                                 → 종료 코드 0, 4.25초(기록 포함), 39MiB, 실패 0
lineup  episodes  team_score  extraction_rate  secured_loot
RRR           30        0.67            0.011          0.00
GGG           30       13.33            0.089          0.80
RGG           90        9.67            0.063          0.59
GGG − RRR team_score: 차이 평균 +12.667 (n=30, 큼 8 · 같음 21 · 작음 1, 부호 검정 p=0.0391)

# 같은 실험을 PYTHONHASHSEED=0·4242 두 프로세스로
episodes.csv·paired.csv 바이트 동일, agents.csv(latency 열 제외)·summary_by_policy.csv(latency 행 제외) 동일,
150 에피소드 최종 체크섬 모두 동일
```

- 이 수치는 기능 확인용이다. Random·Greedy 정식 비교와 해석은 F12에서 한다. 두 정책 모두 탈출률이 10% 아래이고 30개 시드 중 21개에서 GGG와 RRR의 점수가 같았다(둘 다 0). F06·F07에서 본 "기억 없는 Greedy가 탈출구를 다시 못 찾는다"가 그대로 보인다.
- 실제 실행에서 invalid·fallback은 0건이다(Random은 `legal_actions`에서만 고르고 두 정책 모두 예외가 없다). 그 경로는 손으로 만든 이벤트(T-F09-01, POLICY_ERROR 테스트)로만 확인했다.
- 변형 테스트(지표·실험·CLI·기록기 코드를 일부러 틀리게 바꿔 테스트가 실패하는지 확인, 바이트코드 없이) 46가지가 모두 실패했다: BAD_RETURN을 invalid에서 뺌, conflict 분모를 결정 수로, fallback을 POLICY_ERROR만, secured_loot를 상태와 무관하게, 백분위 floor, 방문에서 시작 칸 제외, Invalid에서 BLOCKED_OCCUPIED 제외, 미탈출 인벤토리를 확정 수집품에 포함, 탈출률 분모 고정, 회전 방향 반대, 회전 중복 제거 없음, 에피소드 순서 시드 우선, 부분 실패 시드도 짝에 포함, 단측 부호 검정, 차이 a − b, 쌍·요약 표준편차를 모집단 식으로, 요약 평균을 n − 1로, min·max 뒤바꿈, `b_greater`·`b_less` 열 뒤바꿈, 쌍 방향 뒤집기, 회전 평균 대신 첫 회전, 기대 회전 수가 `rotate_seats` 무시, 모르는 키·중복 lineup(대소문자 포함)·정책 수·없는 lineup·중복 비교·이름 길이 검사 제거, 에피소드 실패를 격리하지 않음, `record_observations`·overrides 무시, 최종 status 항상 completed, 중단 시 manifest 갱신 안 함, 진행 중 에피소드 표시 안 함, `run()` 두 번 허용, 시작 실패 시 디렉터리 남김, seat 0부터, episodes.csv에서 실패 제외, 실패가 있어도 종료 코드 0, 디렉터리 충돌을 1로, dry-run이 실행, 기록기 가중치 기본값, 기록기가 지표용 줄을 모으지 않음, 지표 실패 시 실패 기록 안 씀.

- 독립 코드 리뷰(code-reviewer 에이전트, 의견만, 차단 0·중간 3·낮음 11)를 반영했다. 리뷰어는 지표 15개와 `paired.csv`·`summary_by_policy.csv`를 따로 짠 스크립트로 150 에피소드 전체에 다시 계산해 불일치 0을 확인했다.
  - 중간 1: lineup `RRR`과 `rrr`을 같이 쓰면 macOS(대소문자 무시 파일 시스템)에서 에피소드 디렉터리가 겹쳐 `rrr` 쪽이 모두 `FileExistsError`로 실패하고 종료 코드 1이었다(리뷰어 재현). 중복 검사를 `casefold()`로 바꿔 설정 오류(종료 코드 2)로 만들고 DD-22 문장을 고쳤다.
  - 중간 2: 통합 테스트의 소규모 실험(설계 T-F09-04의 `max_ticks = 30`)은 모든 에피소드 점수가 0이라 `paired.csv`가 늘 0/2/0, p = 1.0이었다. 쌍 방향 뒤집기, 첫 회전만 쓰기, 모집단 표준편차, 평균을 n − 1로, min·max 뒤바꿈, 승/패 열 뒤바꿈, `rotate_seats` 무시 7가지 변형이 전체 테스트를 통과했다(리뷰어 재현). `tests/unit/test_aggregates.py`(손으로 정한 점수의 가짜 결과로 평균·표준편차·승/무/패를 손계산 값과 비교, `rotate_seats = false` 포함)를 더하고, T-F09-05를 200 Tick·시드 4개 설정의 하위 프로세스 두 개(`PYTHONHASHSEED` 0·12345)로 바꾸고, 실제 실행의 `paired.csv`를 `episodes.csv`로 따로 계산해 맞추는 테스트를 더했다. 위 7가지 변형은 이제 모두 실패한다.
  - 중간 3: `on_end`의 지표 계산이 예외를 내면 Runner는 `on_error`를 부르지 않으므로 기록이 `running`으로 남았다. 지표를 먼저 계산하고, 실패하면 기록기가 `on_error`와 같은 실패 기록(`last_tick` = 쓴 줄 수)을 쓴 뒤 예외를 다시 낸다.
  - 반영한 낮음: 이름·lineup id 길이 제한(300자 이름이 실행 중 `OSError`로 종료 코드 1이던 것), `start()`의 manifest 쓰기 실패 시 디렉터리 지우기, 중단 시 진행 중 에피소드 `aborted`, 기록기 메모리를 `tick`·`agents`만(긴 에피소드에서 Tick당 약 7.7KB → Agent 기록만), 중복 비교 거절, `run()` 두 번 거절, 결정론 테스트를 하위 프로세스로.
  - 반영하지 않은 낮음: ① 진행 출력 콜백의 예외(예: `| head -1`의 `BrokenPipeError`)가 실험을 `aborted`로 멈춘다. 출력할 곳이 없어진 실험을 계속 돌리는 것보다 멈추는 편이 자연스럽다고 보고 두었다. ② `agent_metrics`가 점수 식을 다시 계산한다(`final["score"]`를 쓰지 않음). 설계 인터페이스(`weights` 인자)대로 두고, 기본값이 아닌 가중치에서 Runner 점수와 같은지 테스트로 고정했다. ③ overrides 오류의 `ConfigError.key`가 `experiment.overrides.` 접두어 없이 F02 키다. 메시지에는 시나리오 파일과 `experiment.overrides`가 함께 나온다. ④ `dumps_document`·`_write_document`의 인자 타입을 `object`로 넓혀 manifest·초기 상태의 `JsonValue` 정적 검사가 약해졌다. float 허용 문서 타입을 따로 두는 것은 F10에서 기록을 읽는 타입을 정할 때 같이 본다. ⑤ `_write_document`가 기록기와 실험 모듈에 같은 세 줄로 있다(기록기의 것은 테스트가 바꿔 끼우는 비공개 함수라 공개로 바꾸지 않았다).

### 알려진 문제

- 실험은 순차 실행이고 이어서 돌리는 기능이 없다. 중간에 멈추면(`aborted`) 처음부터 다시 돌린다. 150 에피소드 4초라 지금은 문제가 아니다. LLM 정책(F15)처럼 에피소드가 비싸지면 manifest의 에피소드 상태로 이어 돌리기를 붙인다.
- 쌍 비교 검정은 정확 부호 검정뿐이다(동률을 버려서 검정력이 낮다. 기본 실험은 30개 시드 중 21개가 동률). Wilcoxon 부호순위 검정 등이 필요해지면 scipy 도입을 별도 결정으로 다룬다(설계 "위험·미결정").
- `summary.json`에 `metrics`가 생겼지만 `SCHEMA_VERSION`은 1이다. F10 리더는 `metrics`를 선택 키로 읽고 모르는 키를 거절하지 않아야 한다.
- 실험 설정에 정책 파라미터가 없다(위 결정). F07의 `policy_params` 오타 미검출, F06의 `make_policy()` `TypeError` 감싸기, `params` float 표현(F13)은 그대로다.

### 다음 후보

- F10 리플레이와 체크섬 검증 (#11). F08에만 의존하고 이미 풀렸다. `load_run()`은 F08 "다음 후보"에 적은 대로 `test_recorder_determinism.py`의 `_spec()`·`_state()`에서 시작하고, `summary.json`의 `metrics`는 선택 키로 읽는다.
- F12 E01 기준선 실험 (#13). F09에 의존하므로 이 PR이 develop에 머지되면 시작할 수 있다. `configs/experiments/baseline.toml`을 `e01_baseline.toml`로 옮기고 파일럿(시드 1000~1004)을 더하면 된다. F10이 먼저 머지되면 모든 에피소드를 `verify_run()`으로 검증한다.

## 2026-12-16 F10 리플레이와 체크섬 검증

이슈 #11 · PR #40 · 브랜치 `feature/13_replay-verify` · 설계 `docs/design/F10-replay.md`, DD-02·10·21·23

### 바뀐 구조

- `src/mas_sandbox/telemetry/replay.py` 새 모듈: `load_run`(형식 검사, DD-23), `verify_run`(엔진 재실행 비교, DD-21), `iter_frames`·`observation_at`(재생 데이터), `RunLogError`, `RecordedRun`, `VerifyReport`, `ReplayFrame`. 설계 초안에 `RecordedRun.run_dir`·`public_rules`·`initial`·`states`, `VerifyReport.fields`, `ReplayFrame.observations`, `observation_at()`을 더했다.
- `src/mas_sandbox/telemetry/schema.py`: 엔진이 정하는 Agent 필드를 `record_to_dict()`·`ENGINE_AGENT_KEYS`로 떼어 내고 `_resource_change`를 `resource_change_to_dict`로 공개했다. 기록기와 검증이 같은 함수로 형식을 만든다. `agent_to_dict`의 키 순서와 기록 바이트는 그대로다(T-F08-05 통과).
- `src/mas_sandbox/cli.py`: `replay RUN_DIR [--allow-partial]`. 종료 코드 일치 0, 불일치 1, 읽기 오류 2. manifest `engine_version`이 현재와 다르면 stderr 경고 후 계속.
- 테스트: `tests/unit/test_replay.py`(T-F10-01~08, 필드별 변조, 형식 오류 세부, 관측 재계산), `tests/integration/test_replay_runs.py`(시드 10개 × 배치 3가지, 실험 에피소드, 다른 `PYTHONHASHSEED` 프로세스의 CLI).
- 문서: F10 설계에 구현된 인터페이스와 읽기·검증 규칙, DD-21·DD-23에 F10 구현 내용, F11 설계에 `observation_at`. PLAN §13 Phase 3 "기록 기반 리플레이 및 체크섬 검증", §14.2 "리플레이 최종 상태 및 Tick별 체크섬이 원본과 일치한다"·"손상되거나 버전이 다른 리플레이 파일을 명시적으로 처리한다"를 체크했다. §15 MVP "실행 결과 저장 및 리플레이 가능"은 화면 재생(F11)까지 포함하는 뜻으로 보고 두었다.

### 결정과 이유

- 읽기와 검증을 나눴다. `load_run`은 형식(키·타입, 표준 JSON, Tick 연속, summary와 줄 수의 일관성)만 보고 체크섬·`static_hash`는 계산하지 않는다. 엔진 규칙이 바뀌면 옛 기록의 검증은 실패해야 하지만 재생(DD-21 "보기")은 계속 되어야 하므로, 엔진 코드에 기대는 검사는 모두 `verify_run`에 둔다. 충돌 우선순위 규칙을 바꾼 테스트에서 검증은 Tick 1 `priority` 불일치, `iter_frames`는 141 프레임 그대로다.
- 검증은 상태·체크섬(설계 2단계)에 더해 엔진이 정하는 필드 전부(충돌 우선순위, Agent별 적용 행동·결과·전후 값·수집, 자원 변화, 종료 여부·이유)를 비교한다. 상태만 보면 `outcome`만 바꾼 기록이나 실패한 행동(OUT_OF_BOUNDS)의 `submitted_action`을 WAIT으로 바꾼 기록을 놓친다(적용 결과가 같아 상태가 같다). 정책·Runner가 정하는 필드(`policy_id`, `requested_action`, `fallback`, `reason_summary`, `metadata`, `latency_ns`)는 엔진으로 다시 만들 수 없어 Tick 비교에 넣지 않는다.
- 기록된 관측도 검증한다(리뷰 중간 2). 관측은 Tick 시작 상태의 순수 함수(DD-10)이고 F11이 기록된 관측을 그대로 보여 줄 것이라, 검증을 통과한 기록에서 변조된 관측이 화면에 나오면 안 된다. 관측을 기록한 140 Tick 실행 하나의 검증이 약 9ms에서 약 28ms(10회 중앙값)로 늘지만 실험은 관측을 기록하지 않는다.
- 끝난 실행의 summary도 검증한다(리뷰 중간 3). F12 집계가 `summary.json`(Agent 점수와 `metrics`)을 읽으므로 Tick만 맞고 점수가 바뀐 기록이 "검증 통과"면 안 된다. 최종 상태로 Agent 결과를, events로 지표를 다시 계산해 비교하고, 모든 Tick이 맞았으므로 `first_mismatch`는 `None`, 필드는 `summary.agents`·`summary.metrics`처럼 쓴다. 점수 가중치는 `public_rules`에서 가져온다(엔진 쪽 기록이고 Runner가 같은 시나리오 값으로 만든다).
- 비교는 JSON 값으로 하되 타입까지 같아야 한다. 파이썬에서는 `0 == 0.0 == False`라 `==`만 쓰면 `inventory_before: false`를 놓친다. 기록에만 있는 키(WAIT의 `direction` 등)도 불일치다.
- 초기 상태는 Tick 0으로 따로 비교한다(`static_hash`, 정규화 상태, 체크섬). `first_mismatch == 0`이면 초기 상태부터 다르다는 뜻이고 `ticks_checked`는 일치를 확인한 Tick 수(불일치면 `first_mismatch - 1`)다.
- 엔진이 기록된 행동을 받지 않으면(ACTIVE Agent 기록 누락 등 DD-08 위반) 예외 대신 그 Tick의 `agents` 불일치로 보고한다. 손상된 기록에 대해 `replay`가 traceback 없이 종료 코드 1로 끝나게 하려는 것이다.
- "잘린 줄"은 줄바꿈 없이 끝난 마지막 조각이다. 기록기는 `줄 + "\n"`을 한 번에 쓰고 flush하므로, 쓰다 멈춘 줄에는 줄바꿈이 없다. 줄바꿈까지 쓴 줄이 깨졌으면 마지막 줄이라도 손상으로 본다(`--allow-partial`로도 넘어가지 않는다).
- manifest가 `running`인 기록(줄은 완전하지만 끝맺지 못한 실행)도 중단된 실행으로 본다. F08 알려진 문제("summary·manifest 쓰기가 실패하면 `running`으로 남는다")의 처리다. `failed` 실행은 기록된 Tick이 모두 완전하므로 `--allow-partial` 없이 읽고 검증한다.
- 파일 최상위의 모르는 키는 받고, 엔진 입력(`spec`·`rules`·`public_rules`·`state`)은 키가 정확히 같아야 한다. F09가 `summary.json`에 `metrics`를 버전을 올리지 않고 더했으므로 최상위는 열어 둔다. 엔진 입력의 모르는 키는 그 뜻을 버린 채 검증하게 되므로 막는다.
- 표준 JSON만 받는다. 파이썬 `json`은 기본으로 `NaN`·`Infinity`를 받고 중복 키를 뒤 값으로 조용히 덮어쓰는데, 기록기는 둘 다 쓰지 않으므로 손상으로 본다.
- 오류·불일치 메시지는 "필드: 기대, 실제" 형식으로 썼다. "{필드}는"처럼 조사를 붙이면 필드 이름에 따라 "값는", "type는"처럼 틀린다.
- F09에서 넘어온 "float 허용 문서 타입" 문제: 읽는 쪽은 `Mapping[str, object]`로 두고 필요한 키만 좁혀 읽는다. 쓰는 쪽(`dumps_document`) 타입은 바꾸지 않았다.
- 엔진 예외는 `ValueError`·`TypeError`(입력 계약 위반)만 불일치로 바꾸고 그 밖의 예외는 그대로 낸다(리뷰 낮음 6). 엔진 자체 버그가 "기록 불일치"로 가려지지 않게 하려는 것이다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 727 passed (F09 602개에서 125개 늘었다)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 59 files already formatted
uv run mypy src                  → Success: no issues found in 28 source files
uv run mypy --strict tests       → Success: no issues found in 31 source files

# Python 버전 간 재현 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, 727 passed, uv.lock 변경 없음

# 검증 예시 (README의 시드 1000 RGG 실행)
uv run python -m mas_sandbox replay runs/<run_id>
                                 → 종료 코드 0, "검증 통과 · 초기 상태와 Tick 120개 모두 기록과 같다", 최종 체크섬 5291da41…
Tick 30 agent_02의 MOVE N(성공)을 WAIT으로 고친 기록
                                 → 종료 코드 1, "첫 불일치 tick 30 · 다른 필드 state, checksum, agents · 일치한 Tick 29개"
마지막 줄을 잘라 낸 기록         → 종료 코드 2 "중단된 실행, 마지막 정상 tick=139", --allow-partial이면 139 Tick 검증
없는 디렉터리                    → 종료 코드 2

# 30개 시드(1000~1029) × RRR·GGG·RGG = 90 에피소드를 기록하고 모두 검증
관측 없이: 12,096 Tick, 불일치 0, 읽기+검증 1.36초
관측 포함: 12,096 Tick, 불일치 0, 읽기+검증 3.39초(관측 재계산 비교 포함)
기본 실험(baseline.toml, 150 에피소드)의 에피소드 디렉터리 전부 → 불일치 0
```

- 변형 테스트(리플레이·CLI·schema 코드를 일부러 틀리게 바꿔 테스트가 실패하는지 확인, 바이트코드 없이) 59가지가 모두 실패했다. 검증 쪽: `applied_action`으로 재실행, 초기 상태 비교 생략, 타입 무시 비교, checksum·priority·resource_changes·Agent 기록·관측 비교 생략, 정책 필드까지 비교, 기록에만 있는 키 무시, 목록 길이 무시, `ticks_checked = tick`, 엔진 예외를 잡지 않음, summary 검증 생략, 생존 Tick 시작값 1, 점수 가중치 뒤바꿈, 지표 비교 생략, 지표의 policy_id 비움, 지표 계산 예외 처리 없음, 관측 재계산 실패 처리 없음, 경로 키 이스케이프 생략. 읽기 쪽: Tick 연속·줄 schema_version·state.tick·초기 tick 0 검사 생략, 잘린 줄 무시, 줄바꿈 있는 깨진 마지막 줄을 잘림으로, running을 끝난 실행으로, partial 항상 거짓, ticks_run·last_tick·final_checksum·summary status 검사 생략, completed인데 summary 없음 허용, 종료 뒤 줄 허용, bool을 정수로, 모르는 키 허용, public_rules 일관성·중복 키·NaN·중복 자원 칸·Agent 구성·중복 agent 항목·submitted_action 형식·격자 범위 검사 생략, stat 오류를 그대로, 일반 파일 검사 생략(FIFO 테스트가 멈춰 시간 초과로 판정), 끝난 실행 뒤 조각 허용. 재생 쪽: 관측을 Tick 뒤 상태로, frame 0 생략, 관측 누락, `observation_at` 범위 검사 생략. CLI: 불일치를 0으로, 읽기 오류를 1로, 버전 경고 없음, `--allow-partial` 무시, 출력 이스케이프 생략, summary 불일치 문구. schema: 엔진 키 순서 바뀜.
- 처음 44가지 중 2가지가 살아남아 테스트를 더했다: "기록에만 있는 키 무시"(처음 넣은 사례가 마침 MOVE라 값 차이로 잡혔을 뿐 여분 키를 시험하지 못했다. 방향이 없는 행동을 골라 `direction`을 붙이는 테스트로 바꿨다)와 "실패 실행의 `last_tick` 검사 생략". 리뷰 반영 뒤 더한 15가지 중 "summary 불일치 CLI 문구"가 살아남아 CLI 테스트를 더했다.

- 독립 코드 리뷰(code-reviewer 에이전트, 의견만, 차단 0·중간 3·낮음 7)를 반영했다. 리뷰어는 develop의 기록기와 이 브랜치의 기록기가 시드 20개 × 관측 유무 5,880줄을 바이트까지 같게 쓰는 것, fallback 131건이 든 실행·실패 기록 3종·실험 에피소드에서 오탐이 없는 것, 4300자리 넘는 정수·깊은 중첩·디렉터리로 된 manifest가 모두 `RunLogError`로 끝나는 것을 확인했다.
  - 중간 1: 부모 디렉터리 권한이 없거나 이름이 너무 길면 `Path.exists()`가 `OSError`를 그대로 내 CLI가 traceback과 종료 코드 1로 끝났다(리뷰어 재현). `stat`으로 바꾸고 "없음" 말고는 `RunLogError`로 만든다.
  - 중간 2(기록된 관측 미검증), 중간 3(summary 미검증): 위 결정대로 둘 다 검증한다.
  - 낮음 1: 기록의 키에 짝 없는 서로게이트가 있으면 `replay`가 출력에서 `UnicodeEncodeError`로 죽었다. 경로 키를 repr로 쓰고 CLI 출력을 이스케이프한다.
  - 낮음 2: 끝난 실행 뒤에 붙은 조각을 "중단된 실행"으로 보고 `--allow-partial`로 summary 검사를 건너뛰었다. 줄 수가 이미 summary와 맞으면 손상으로 본다.
  - 낮음 3: `events.jsonl`이 FIFO면 무한히 기다렸다. 읽기 전에 일반 파일인지 본다.
  - 낮음 4: 격자 밖 좌표를 읽기에서 받아 `observation_at`이 문서에 없는 예외를 냈다. 좌표 범위를 읽을 때 본다. 모르는 agent_id의 `KeyError`는 `build_observation()`과 같은 동작이라 두었다.
  - 낮음 6: 엔진 예외 범위를 `ValueError`·`TypeError`로 좁혔다.
  - 낮음 7(절차): 첫 커밋에 문서가 없다는 지적. 문서는 같은 PR의 다음 커밋으로 넣었다.
  - 반영하지 않은 낮음 5: manifest의 시드·정책 배치·시나리오와 초기 상태의 연결은 보지 않는다. 확인하려면 manifest 설정과 맵 파일로 월드를 다시 만들어야 해 이번 범위를 넘는다. 점수 가중치는 summary 검증이 `public_rules`로 점수를 다시 계산하므로 `public_rules`를 바꾸면 잡힌다. 알려진 문제에 남긴다.

### 알려진 문제

- manifest(시드, 정책 배치, 시나리오 설정)를 바꿔도 검증은 통과한다(리뷰 낮음 5). manifest 설정과 맵 파일로 월드를 다시 만들어 `initial_state.json`과 비교하는 검사를 붙이면 막을 수 있다.
- 검증은 기록이 엔진과 맞는지만 본다. 엔진으로 처음부터 다시 만든 기록(일관된 위조)은 막지 못한다.
- 엔진 규칙이나 지표 정의(F09)를 바꾸면 옛 기록의 검증은 실패한다(재생은 스냅샷으로 계속 된다). 그런 PR에는 "이전 기록 검증 불가"를 적는다.
- 이전 `schema_version` 변환기는 없다(설계의 범위 밖, 스키마가 처음 바뀔 때).
- `RecordedRun`의 dict는 파일에서 읽은 그대로라 바꿀 수 있다(읽기 전용으로 감싸지 않았다).
- F07의 `policy_params` 오타 미검출, F06의 `make_policy()` `TypeError` 감싸기, `params` float 표현(F13)은 그대로다.

### 다음 후보

- F11 관찰 Viewer (#12). F05·F10에 의존하고 둘 다 풀렸다(이 PR이 develop에 머지되면). `iter_frames()`가 Tick 0부터 상태·Agent 기록·기록된 관측을 주고, 관측이 없으면 `observation_at(run, tick, agent_id)`로 다시 계산한다. 직전 프레임에서 이미 비활성인 Agent는 `ValueError`이므로 관측 모드를 끄거나 마지막 관측을 보여 준다(F11 설계 4단계). Pygame 도입과 버전 고정은 F11에서 한다(DD-28).
- F12 E01 기준선 실험 (#13). F09에 의존하고 이미 풀렸다. 모든 에피소드에 `verify_run()`을 돌린다(기본 실험 150 에피소드가 불일치 0인 것을 확인했다). F11과 서로 독립이라 어느 쪽이든 먼저 할 수 있다. 번호 순서상 F11이 먼저다.

## 2026-12-16 F11 관찰 Viewer

이슈 #12 · PR #42 · 브랜치 `feature/14_pygame-viewer` · 설계 `docs/design/F11-viewer.md`, DD-02·21·28

### 바뀐 구조

- `src/mas_sandbox/viewer/` 새 패키지. `__init__.py`는 Pygame을 불러오지 않는다.
  - `controller.py`(Pygame 없음): `ViewFrame`, `Vision`(렌더링용 관측 요약), `SourceInfo`, `FrameSource` Protocol, `LiveSource`(Runner `step()`), `ReplaySource`(`load_run()` 기록을 `iter_frames()` 스냅샷 그대로), `ViewerController`(재생·정지·한 Tick·속도·리셋·Agent 선택·관측 모드, 경과 시간 누적기), `describe_events`, `vision_from_observation`·`vision_from_dict`, `action_text`.
  - `pygame_viewer.py`: `PygameViewer`(PLAN §12.1 배치 렌더링, `handle_key`, `frame_once`, `run`), `run_viewer`.
- `src/mas_sandbox/cli.py`: `run ... --view`(`--headless`와 상호 배타), `replay RUN_DIR --view`. `run`의 `--out`·`--record-observations` 기본값을 `None`으로 바꿔(동작은 그대로 `runs`·켜짐) `--view`와 함께 준 것을 알아본다. 시나리오 설정 읽기를 `_scenario()`로 떼어 `run`·`run --view`가 같이 쓴다.
- `pyproject.toml`·`uv.lock`: `[project.optional-dependencies] viewer`와 dev 그룹에 `pygame-ce>=2.5.8`(lock 2.5.8).
- 테스트: `tests/unit/test_viewer_controller.py`(T-F11-01~04, 관측 프레임 대응, 기록 관측 fallback, 이벤트 문구, 선택·속도), `tests/unit/test_viewer_render.py`(T-F11-05·06, 키, 관측 모드 픽셀, CLI `--view`).
- 문서: DD-28에 라이브러리 확인 결과와 구현 규칙, F11 설계의 인터페이스를 구현된 형태로. PLAN §13 Phase 3 "Pygame 격자 렌더링 및 Agent·자원 표시"·"선택 Agent 정보, 이벤트 로그, 관측 범위 표시"·"Play/Pause/Step/Speed/Reset 제어", §14.2 "Viewer와 Headless의 상태 전이가 일치한다"를 체크했다. F12가 아직 머지되지 않아 §17 MVP 점검은 F12에서 한다.

### 결정과 이유

- 라이브러리는 pygame-ce 2.5.8(DD-28). 개발 Python 3.12.14에서는 pygame 2.6.1과 pygame-ce 2.5.8 모두 창·도형·글꼴·키 이벤트 예제가 돌았지만, PATH의 Python 3.14.7에 pygame 2.6.1은 cp314 휠이 없어 DD-11 교차 버전 확인이 깨진다. pygame-ce는 두 버전 모두 휠이 있다.
- `run --view`는 기록하지 않는다. reset이 Runner를 새로 만들어 기록 하나가 화면의 실행과 맞지 않게 되고, 창을 중간에 닫으면 `running` 기록이 남는다. `--no-record`가 없으면 stderr로 알리고, `--out`·`--record-observations`를 함께 주면 조용히 무시하지 않고 종료 코드 2로 거절한다(리뷰 낮음 6). 기록하며 보려면 `run` 뒤 `replay --view`. Viewer 실행이 Headless와 같다는 것은 T-F11-01이 보증한다.
- `replay --view`는 검증하지 않는다(DD-21 "보기"). 판정을 바꾼 기록, `engine_version`이 다른 기록도 끝까지 재생하고 0으로 끝난다(테스트). 검증은 `--view` 없이 `replay`.
- 프레임 k의 관측은 Tick k에 결정하며 받은 관측(프레임 k-1 상태로 만든 것)이다. 패널의 "Last action (tk)"과 짝이 맞는다. 프레임 0은 Tick 1의 관측, Tick을 ACTIVE로 시작하지 않은 Agent는 마지막 관측(F11 설계 4단계의 "마지막 관측을 보여 준다"를 골랐다). 전체 보기는 지금 ACTIVE인 Agent의 시야만 칠하고 소진·탈출한 Agent의 마지막 시야는 관측 모드에서만 보인다(리뷰 낮음 1).
- 전체 보기의 시야 마름모는 프레임 k 상태로 만든 Tick k+1의 관측(`ViewFrame.next_visions`)을 칠해 Agent가 그려진 위치가 중심이다. 처음에는 Tick k 관측을 칠해 이동한 Agent와 한 칸 어긋났고 PR #42 리뷰에서 고쳤다(아래). 관측 모드는 Tick k 관측 그대로라 패널의 Pos·Energy(Tick 뒤 상태)와 다를 수 있어 관측 줄에 관측 위치(`View OBSERVATION | t20 obs at (13, 4)`)를 쓴다. 전체 보기 줄은 `View WORLD | vision for t21`이다.
- 재생은 기록된 관측을 먼저 쓴다. `load_run()`은 관측이 객체인지까지만 보므로 `vision_from_dict`가 형식, 격자 범위, tick, agent_id를 확인하고(자기 위치가 그 Tick 시작 상태와 같은지는 `ReplaySource`가 본다), 틀리면 `observation_at()`으로 다시 계산한다. 그것도 실패하면(규칙이 바뀐 옛 기록 등) 그 Agent의 관측을 비운다. 값이 엔진과 같은지는 `verify_run()`의 일이라 보지 않는다.
- Live 프레임의 `records`는 기록기와 같은 `agent_to_dict()`로 만든다. 그래서 Live·Replay 패널 코드가 같은 dict를 읽고, 같은 실행의 events.jsonl과 `latency_ns`만 다르다(테스트).
- 속도는 1·2·5·10·30 Tick/초(기본 5). `update()` 한 번에 따라잡는 Tick은 `speed`개까지이고 나머지는 버린다. 멈춘 동안의 시간은 따라잡지 않는다. `step()`은 재생을 멈추고 한 Tick, `reset()`은 멈추고 Tick 0이며 선택 Agent·관측 모드·속도는 유지한다. Live reset은 첫 Runner가 정리한 인자(lineup 사본, 파라미터 사본, policy_seed)로 다시 만들어, 부른 쪽이 넘긴 list·dict를 나중에 바꿔도 같은 실행이 나온다.
- 화면 글자는 ASCII만 쓴다. Pygame 기본 글꼴에 한글이 없어 기록에서 온 ASCII 밖 글자는 `\uXXXX`로 보인다. 정책의 `reason_summary`는 지금 모두 ASCII다.
- Pygame은 `display`와 `font`만 초기화한다(소리·조이스틱 이벤트를 받지 않게). `pygame_viewer`가 import 전에 `PYGAME_HIDE_SUPPORT_PROMPT=1`을 설정해 pygame-ce의 안내 문구가 CLI 출력에 섞이지 않는다.
- Viewer 의존성 확인은 명령을 해석한 직후에 한다. Pygame이 없으면 설정을 읽기 전에 안내와 종료 코드 2로 끝난다. Viewer 안의 오류(디스플레이 없음, Runner 실패)는 1이다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 817 passed (F10 727개에서 90개 늘었다, PR #42 리뷰 반영 7개 포함)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 64 files already formatted
uv run mypy src                  → Success: no issues found in 31 source files
uv run mypy --strict tests       → Success: no issues found in 33 source files

# Python 버전 간 확인(DD-11): 임시 venv에 PATH의 3.14.7로 같은 lock을 설치
UV_PROJECT_ENVIRONMENT=<임시 폴더>/venv uv run --frozen --python "$(command -v python3)" pytest -q
                                 → Python 3.14.7, pygame-ce 2.5.8, 817 passed, uv.lock 변경 없음

# 처리량(PLAN §14.3, 시드 42 RGG 140 Tick, 5회 중앙값, SDL_VIDEODRIVER=dummy)
Headless run()                   → 22.9ms (리뷰 반영 뒤 22.8ms)
ViewerController.step()만        → 22.8ms (관측 요약·Agent 기록 dict를 만들어도 차이 없음)
                                   리뷰 반영 뒤 31.3ms (전체 보기용 다음 Tick 관측을 Tick마다 한 번 더 만든다)
그리기+flip 1프레임              → 전체 보기 0.88ms, 관측 모드 0.98ms (중앙값)
```

- 실제 창 확인(무인 작업, 사람이 화면을 보지는 못했다): 기본 cocoa 드라이버로 1000×680 창을 열고, 키 이벤트를 이벤트 큐에 넣어 실제 루프(`frame_once` + `Clock.tick(60)`)로 진행했다. Live: Space 재생(속도 5, 2초에 9~10 Tick) → `+` 속도 10(1초에 10 Tick) → Space 정지 → `→` 한 Tick(20) → `2` agent_02 → `V` 관측 모드 → Tab agent_03 → `R` Tick 0 → Esc 종료. Replay: 속도 30으로 140 Tick까지 약 5초, 상태 `ENDED: ALL_INACTIVE`, 소진된 agent_01의 관측 모드는 마지막 관측(t120, recorded). 저장한 화면 캡처로 격자·자원·Agent·시야 마름모·패널·조작 안내가 그려진 것을 확인했다. 실제 키보드 입력과 사람 눈으로 본 화면 품질은 사용자가 확인해야 한다.
- 변형 테스트(Viewer·CLI 코드를 일부러 틀리게 바꿔 테스트가 실패하는지, 바이트코드 없이) 53가지가 모두 실패했다. 처음 돌린 41가지 중 7가지가 살아남아 테스트를 더했다: 따라잡기 상한(1~10배 구간을 시험하지 않았다), done 프레임을 받은 step에서 `ended`(한 번 더 물어도 결과가 같아 놓쳤다), 속도 변경 때 누적 시간 버리기, 관측 모드의 시야 밖 자원·Agent(어둡게 덮여 원래 색이 아니라서 "그리지 않음"과 "그렸다가 덮음"을 구분하지 못했다. 지금은 아무것도 없는 어두운 빈 칸과 같은 색인지 본다), `frame_once`의 시간 진행, 비활성 Agent의 관측 기록 무시(정상 기록에서는 결과가 같고 변조 기록에서만 갈린다). 상호 배타 그룹을 지운 변형은 테스트가 실제 이벤트 루프에 들어가 멈췄다. 창을 열면 안 되는 테스트는 루프를 예외로 바꿔 끼워 멈추지 않고 실패하게 했다.
- 독립 코드 리뷰(code-reviewer 에이전트, 의견만, 차단 0·중간 2·낮음 7)를 반영했다. 리뷰어는 791개 테스트·mypy·ruff를 다시 돌리고 dummy 드라이버로 시나리오를 재현했다. 설계 선택(기록하지 않는 `run --view`, 무검증 `replay --view`, 프레임 k = Tick k 관측, 속도·리셋의 결정성, 레이어링)에는 동의했다.
  - 중간 1: 기록된 관측의 좌표를 검사하지 않아, `visible_tiles`에 `[10**20, 0]`을 넣은 기록에서 `replay --view`가 Pygame `TypeError`로 종료 코드 1이 됐다(int64 안쪽의 격자 밖 좌표는 패널 위에 그려졌다). `vision_from_dict`가 격자 범위와 tick을 확인하고 틀리면 다시 계산한다. CLI 테스트도 더했다.
  - 중간 2: 문서·PROGRESS가 커밋에 없었다(리뷰 시점에 작업 중). 같은 PR에 넣었다.
  - 낮음 1: 관측 모드에서 그려진 위치(Tick 시작)와 패널 Pos(Tick 뒤)가 다르고, 소진된 Agent의 낡은 시야가 전체 보기에 남았다. 관측 줄에 관측 위치를 쓰고, 전체 보기는 ACTIVE Agent의 시야만 칠한다.
  - 낮음 2: `replay . --view`에서 이름이 빈칸. manifest `run_id`(없으면 절대 경로의 이름)를 쓴다.
  - 낮음 3: `set_mode` 실패 시 `display`가 초기화된 채 남았다. 생성자에서 정리하고 다시 던진다.
  - 낮음 4: 패널 글자 자르기가 한 글자 폭보다 좁으면 끝나지 않을 수 있었다. 두 글자 이상일 때만 자른다.
  - 낮음 6: `run --view --out X`가 안내만 하고 무시했다. 종료 코드 2로 거절한다.
  - 낮음 7: 테스트 공백(검증 실패·버전이 다른 기록의 `--view` 재생, `--policy-seed`·`--max-ticks` 반영, 재생 중 파일을 다시 열지 않음, 하드코딩한 빈 칸 좌표)을 채웠다.
  - 반영하지 않은 낮음 5: 관측이 없는 기록의 `rules.vision_radius`를 아주 크게 바꾸면 `ReplaySource`가 관측을 미리 계산하다 창이 뜨기 전에 멈춘다. F04 시야 계산과 F10 `load_run`(규칙 값의 범위를 보지 않는다)부터 있던 동작이고 `verify_run`도 같다. 알려진 문제에 남긴다.
- PR #42 리뷰 댓글(사용자) 반영, 2026-12-16:
  - ① 전체 보기의 시야 마름모가 이동한 Agent와 한 칸 어긋났다. 시드 42 RGG 재생에서 ACTIVE Agent-프레임 360개 중 314개가 어긋났고(예: Tick 30 agent_02는 (12, 6)에 그려지고 마름모 중심은 (13, 6)), 고친 뒤 0개다. `ViewFrame.next_visions`(프레임 상태로 만든 다음 Tick 관측, ACTIVE Agent만)와 `ViewerController.next_vision()`을 더하고 전체 보기는 이것을 칠한다. Live는 `build_all(result.state)`로 만든다(Runner가 다음 step에서 만드는 관측과 같다). 관측을 Tick마다 한 번 더 만들어 140 Tick의 `step()`이 22.8ms에서 31.3ms가 됐다(Tick당 약 0.06ms, 속도 30에서도 무시할 수준). Replay는 다음 프레임의 관측(기록 또는 `observation_at()`)을 그대로 쓰므로 관측을 더 만들지 않고, 기록된 다음 Tick이 없는 중단된 기록의 마지막 프레임만 그 상태로 `build_observation()`한다(`recomputed`). 끝난 에피소드의 마지막 프레임에는 ACTIVE Agent가 없어(엔진이 `max_ticks`에서 TIMED_OUT으로 바꾼다) 비어 있다. 기록된 관측의 자기 위치가 그 Tick 시작 상태와 다르면(격자 안이라 형식 검사는 통과) 다시 계산해, 변조된 기록에서도 마름모 중심이 Agent 위치다. 관측 모드는 그대로 Tick k에 결정한 관측이다. 테스트 7개를 더했다(Live·Replay 기록/재계산의 `next_visions` = 다음 프레임 관측·중심 = Agent 위치, 중단된 기록의 마지막 프레임, 자기 위치가 틀린 기록, Live·Replay 화면에서 새로 보이는 칸은 칠하고 벗어난 칸은 칠하지 않는 픽셀 확인). 새 코드를 7가지로 일부러 틀리게 바꿔(전체 보기에 결정 관측, Live·Replay 다음 관측을 이번 관측으로, 마지막 프레임 재계산 생략, 패널 줄의 Tick, 비활성 Agent 시야, 자기 위치 검사 제거) 모두 테스트가 실패하는 것을 확인했다. 독립 리뷰(code-reviewer, 차단 0·중간 0·낮음 4)의 처리량 문서, 끝난 프레임 설명, 기록된 자기 위치, docstring 지적을 반영했다. dummy 드라이버로 Tick 30 화면을 PNG로 저장해 눈으로 보니 전체 보기는 (12, 6)의 agent_02가 마름모 중심, 관측 모드는 Tick 시작 위치 (13, 6)이 중심이었다.
  - ② summary의 `policy_id`를 manifest lineup·events와 대조하지 않아 `policy_id`와 `metrics`를 함께 바꾼 기록이 `replay` 검증을 통과한다 → 이슈 #43(F10 범위, 이번 PR에서 고치지 않음).
  - ③ `latency_ns`가 매우 크면(`10**400`) `replay`가 `OverflowError` traceback으로 종료 코드 1이 된다 → 이슈 #44(F10 범위, 이번 PR에서 고치지 않음).

### 알려진 문제

- 관측이 없는 기록의 `rules.vision_radius`를 크게 변조하면 재생 준비(`ReplaySource`)와 검증(`verify_run`)이 오래 걸린다. `load_run`이 규칙 값을 시나리오 설정 범위(F02, 반경 1~20)로 확인하면 막힌다.
- 화면 글자는 ASCII만 나온다. 정책이 한글 `reason_summary`를 내면 `\uXXXX`로 보인다(한글 글꼴을 찾아 쓰는 일은 플랫폼마다 달라 미뤘다).
- 패널은 비례 글꼴이라 Agent 목록 열이 정확히 맞지 않는다.
- `run --view`로는 기록을 남길 수 없다(의도, DD-28). 창을 닫을 때 끝난 에피소드는 요약을 출력하지만 파일은 없다.
- 창 크기는 고정이다(격자 크기에 맞춰 칸 12~32px). 50×50보다 큰 맵은 칸이 12px로 작아진다.
- 앞 기능에서 넘어온 문제(F10 manifest 연결 미검증, F07 `policy_params` 오타 미검출 등)는 그대로다. PR #42 리뷰에서 찾은 F10 문제는 이슈 #43(summary `policy_id` 미대조), #44(큰 `latency_ns`의 `OverflowError`)로 남겼다.

### 다음 후보

- F12 E01 기준선 실험과 보고 (#13). F09에 의존하고 이미 풀렸다. 모든 에피소드에 `verify_run()`을 돌리고 README 또는 `docs/EXPERIMENTS.md`에 결과를 쓴다. F11이 develop에 머지된 뒤라면 PLAN §17 MVP 완료 정의를 하나씩 점검해 이 파일에 적는다(F12 설계 "완료 기준").
- F10 버그 #43(검증이 summary `policy_id`를 manifest lineup·events와 대조), #44(큰 `latency_ns`를 종료 코드 1의 traceback 대신 검증 실패로). 둘 다 `telemetry/replay.py` 안의 작은 수정이다.
- 해 볼 만한 Viewer 개선(지금 범위 밖): 한 Tick 뒤로 가기(Replay), 마우스로 Agent 선택, 한글 글꼴.

## 2026-12-16 F10 버그 수정: policy_id 대조(#43), 큰 latency_ns(#44)

이슈 #43·#44 · PR #46 · 브랜치 `feature/15_replay-verify-fixes` · 설계 `docs/design/F10-replay.md`, DD-21·23

### 바뀐 구조

- `src/mas_sandbox/telemetry/replay.py`
  - `load_run()`이 manifest `lineup`을 읽어 `RecordedRun.policies`(agent_id → policy_id, 키 순서 = `spec.agent_ids`)로 돌려준다(`_parse_lineup`). 형식이 틀리면 `RunLogError`(manifest.json).
  - `verify_run()`: Tick 비교의 Agent 항목 키가 `ENGINE_AGENT_KEYS` + `policy_id`(`_VERIFIED_AGENT_KEYS`)이고 `policy_id`의 기대값은 `run.policies`다.
  - `_verify_summary()`: summary Agent 항목에 `policy_id`(lineup 값)를 넣어 비교하고, 같은 Agent 결과로 지표를 다시 계산한다. 지표 재계산 예외에 `OverflowError`를 더했다.
  - 리뷰 반영: `_short()`가 4300자리 넘는 정수를 표시하지 않고, `_brief()`가 엔진·지표 예외 설명을 200자에서 자르고, `_mismatch()`가 `policy_id` 기대값의 출처를 `manifest lineup`으로 쓴다.
- `src/mas_sandbox/viewer/controller.py`: manifest를 느슨하게 읽던 `_replay_policies()`(형식이 틀리면 `?`)를 지우고 `ReplaySource`가 `run.policies`를 쓴다.
- 테스트: `tests/unit/test_replay.py`(#43 재현과 Tick·summary·지표·중단·실패 기록의 `policy_id` 비교, lineup 형식 오류 12가지, 다른 키 허용, CLI 종료 코드 2 / #44 거대값·음수 등 `latency_ns` 4가지 / 리뷰 반영: 4300자리 넘는 재계산 점수, 긴 예외 메시지 자르기 2가지, 여분 `policy_id` 키), `tests/unit/test_policies.py`(등록 id = 인스턴스 `policy_id`), `tests/unit/test_viewer_controller.py`(정책 배치 표시), `tests/unit/test_viewer_render.py`(lineup이 깨진 기록의 `replay --view`는 2).
- 문서: DD-21·DD-23에 "#43 수정에서 더한 것", F10 문서의 인터페이스·읽기 규칙·검증 규칙, README F10 설명과 한계.

### 결정과 이유

- 두 이슈를 PR 하나로 묶었다. 둘 다 `_verify_summary()`를 고쳐 따로 하면 같은 줄에서 충돌하고, F11 PROGRESS "다음 후보"도 둘을 함께 적었다.
- 정책 배치의 기준은 manifest `lineup`이다. 기록기가 실행을 시작할 때 쓰고, 실험 집계와 F12가 읽는 summary의 `policy_id`는 그와 같아야 한다. events·summary의 `policy_id`는 Runner `assignments`(요청한 id), lineup은 정책 인스턴스의 `policy_id`라서 둘이 같다는 것을 등록표 테스트로 고정했다(다르면 정상 기록이 검증에 실패한다).
- events 불일치는 그 Tick의 `agents` 필드로 보고한다(완료 기준대로 새 필드 이름을 만들지 않았다). `policy_id`는 엔진 필드 뒤에서 비교해 엔진 필드 차이를 먼저 보고한다. 메시지의 "재실행" 쪽 값은 lineup 값이다(`tick 5 agents[1].policy_id: 기록 'random', 재실행 'greedy'`).
- lineup 검사는 읽기에서 한다. 비교 기준이 없으면 검증할 수 없으므로 형식 오류(종료 코드 2)다. 그래서 `replay --view`도 lineup이 깨진 기록은 열지 않는다(전에는 `?`로 표시하고 재생했다). agent_id 목록은 순서까지 `spec.agent_ids`와 같아야 하고(기록기가 그 순서로 쓴다), 항목의 다른 키(`policy_version`, `params`)는 보지 않는다(파일 최상위의 허용 규칙과 같다).
- #44는 `compute_metrics()`가 아니라 검증 쪽에서 `OverflowError`를 더 잡았다. 처음에는 `ArithmeticError`로 잡았는데, 분모 0은 지표 코드가 모두 막으므로 `ZeroDivisionError`가 나면 지표 코드의 버그라 F10의 "그 밖의 예외는 그대로 낸다"에 맞게 좁혔다(리뷰 낮음). `compute_metrics()`의 다른 호출자는 실행 중에 잰 값만 넣는다(아래). `load_run`에서 `latency_ns` 범위를 제한하는 형식 규칙은 이슈의 범위 밖이라 두었다.

### #44: 같은 지표 함수를 쓰는 다른 경로

- 기록기(`schema.summary_to_dict()`): 같은 프로세스에서 `perf_counter_ns()` 차이로 잰 `latency_ns`로 지표를 만든다. float 범위를 넘을 수 없다.
- 실험 집계(`runner/experiment.py`의 `write_aggregates`·`_paired`, CLI 출력의 `episode_values`): 같은 실행 안에서 기록기가 방금 쓴 summary.json만 읽는다. 옛 기록을 다시 읽지 않아 변조된 파일이 들어오지 않고, `episode_values`는 `Fraction`이며 판단 시간 지표를 쓰지 않는다.
- Viewer(`replay --view`): 지표를 계산하지 않는다.
- F12: 에피소드마다 `verify_run()`을 돌릴 예정이라 이 수정으로 같이 막힌다.
- 검증 경로 전체: 기록의 정수 칸 345개(events 첫·마지막 줄, summary, manifest, initial_state, 첫 줄 관측 일부)에 `10**400`·`-10**400`·`-1`을 하나씩 넣은 1,035건에서 `replay`가 예외로 끝난 것은 0건이다(종료 코드 0: 66, 1: 456, 2: 513). 0으로 끝난 66건은 검증하지 않는 manifest 값(seed, policy_seed, 시나리오 설정, lineup의 `params`)이다.
- 리뷰가 찾은 "다시 계산한 값이 4300자리를 넘으면 메시지를 만들다 traceback"(develop부터 있던 문제, 아래)을 고친 뒤, 관측 없는 시드 7 기록의 정수 칸 317개에 `±9×10**4299`(읽기가 받는 가장 큰 자릿수)를 넣은 634건에서도 예외로 끝난 것은 0건이다(종료 코드 0: 44, 1: 244, 2: 346, 0은 같은 manifest 값).

### 옛 기록의 검증

기록기 코드는 바뀌지 않았다. develop(f69d841) 코드로 만든 기록 181개(기본 실험 150 에피소드·관측 없음, 단일 실행 시드 1~10 × RRR·GGG·RGG 관측 포함 30개, 시드 77 관측 없음 1개), 25,134 Tick을 이 브랜치로 검증해 불일치 0이었다(3.55초). 정상 기록의 검증 결과는 바뀌지 않는다. 결과가 바뀌는 것은 `policy_id`만 바꾼 기록(통과 → 불일치), lineup 형식이 틀린 기록(통과 → 읽기 오류), `latency_ns`가 float 범위를 넘는 기록(traceback → 불일치)이다.

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run pytest                    → 849 passed (F11 817개에서 32개 늘었다, 리뷰 반영 5개 포함)
uv run ruff check .              → All checks passed!
uv run ruff format --check .     → 64 files already formatted
uv run mypy src                  → Success: no issues found in 31 source files
uv run mypy --strict tests       → Success: no issues found in 33 source files

# 이슈 재현: run --config configs/resource_race.toml --seed 42 --policies random,greedy,greedy
#43 (summary agent_01 policy_id=greedy + 지표 다시 계산)
  develop f69d841 → 종료 코드 0, "검증 통과 · 초기 상태와 Tick 140개 모두 기록과 같다"
  이 브랜치        → 종료 코드 1, "검증 실패 · summary가 다시 계산한 결과와 다르다 · 다른 필드 summary.agents"
                     "summary summary.agents[0].policy_id: 기록 'greedy', 재실행 'random'"
#44 (events 첫 줄 첫 Agent latency_ns=10**400)
  develop f69d841 → OverflowError traceback, 종료 코드 1
  이 브랜치        → 종료 코드 1, "다른 필드 summary.metrics", "summary summary.metrics: 지표를 다시
                     계산할 수 없다: OverflowError: integer division result too large for a float", stderr 없음
```

- 변형 테스트(새 코드를 일부러 틀리게 바꿔 테스트가 실패하는지, 별도 worktree에서 바이트코드 없이) 13가지 중 12가지가 실패했다: Tick의 `policy_id` 비교 생략, 기대값을 기록된 줄에서 가져옴, summary `policy_id`를 기록된 summary에서 가져옴, `ArithmeticError` 빼기, lineup 순서 무시·중복 무시·`policy_id`/`agent_id` 타입 무시·항목 객체 검사 생략·오류 파일 바뀜·lineup 없음 허용, Viewer가 lineup 무시. 살아남은 1가지(지표 재계산에 기록된 summary의 `policy_id`를 씀)는 동작이 같은 변형이다. 지표 계산 전에 summary Agent 비교에서 그 값이 lineup과 같다는 것을 이미 확인했기 때문이다.

- 반영한 리뷰 변경을 7가지로 일부러 틀리게 바꿔(4300자리 보호 제거, 메시지 자르기 제거 2가지, 출처 표시 제거·조건 완화, `OverflowError` 빼기) 모두 테스트가 실패하는 것을 확인했다.
- 독립 코드 리뷰(code-reviewer 에이전트, 의견만, 차단 0·중간 1·낮음 6)를 반영했다. 리뷰어는 844개 테스트·ruff·mypy를 다시 돌리고, 정상 기록(관측 유무, `--max-ticks`, `--policy-seed`, 실험 에피소드 8개, 실패한 실행, 지표 없는 summary, 중단된 실행)이 모두 그대로 통과하는 것과 두 재현을 develop·HEAD에서 확인했다. F08 시점 코드(3f60968)도 lineup·events·summary에 `policy_id`를 모두 쓴다는 것도 확인했다.
  - 중간 1(develop부터 있던 문제): 관측 없는 기록의 `public_rules.score_loot`를 4300자리로 바꾸면 다시 계산한 점수가 한도를 넘어, 불일치 메시지를 만드는 `reprlib`이 `ValueError`를 내 traceback으로 끝났다. #44와 같은 계열이라 이 PR에서 고쳤다(`_short()`).
  - 낮음 1: lineup에서 온 기대값을 "재실행"이라고 표시해 manifest만 바꾼 기록에서 events가 틀린 것처럼 읽혔다. `manifest lineup`으로 쓴다.
  - 낮음 2(develop부터 있던 문제): 지표 재계산 실패 메시지에 기록 값이 통째로 들어가 `latency_ns`가 2MB 문자열이면 2MB 줄을 출력했다. 200자에서 자르고 엔진 예외 설명도 같이 자른다.
  - 낮음 3: `ArithmeticError`가 필요보다 넓다 → `OverflowError`(위 결정).
  - 낮음 4: 테스트 이름·docstring이 실제보다 넓었다(실패한 실행, `--view`). 실패한 실행 사례와 `replay --view` 종료 코드 2 테스트를 더했다.
  - 낮음 6: `latency_ns`=0 사례는 측정값이 마침 0ns면 값이 안 바뀌어 실패할 수 있어 뺐다.
  - 반영하지 않은 낮음 5: manifest lineup(인스턴스 `policy_id`)과 events·summary(Runner `assignments`)의 출처가 다르다. 지금은 등록 id = 인스턴스 `policy_id` 테스트로만 지킨다. 기록기나 Runner를 바꾸는 일이라 이 버그 수정의 범위 밖으로 두고 알려진 문제에 남긴다.

### 알려진 문제

- manifest lineup은 정책 인스턴스의 `policy_id`, events·summary는 Runner가 요청한 id(`assignments`)를 쓴다. 지금 정책은 둘이 같고 등록표 테스트가 지키지만, 등록 키와 `policy_id`가 다른 정책을 더하면 정상 기록이 Tick 1에서 검증에 실패한다(리뷰 낮음 5). 기록기가 `assignments`를 쓰게 하거나 Runner가 시작할 때 둘을 비교하면 막힌다.
- manifest lineup·events·summary를 모두 같게 바꾼 정책 배치 위조는 막지 못한다(정책을 부르지 않는다, DD-21). lineup의 `policy_version`·`params`도 보지 않는다.
- 지표까지 다시 계산해 맞춘 `latency_ns` 변조(음수 포함)는 통과한다. 판단 시간은 다시 잴 수 없는 값이다. `load_run`에서 범위를 제한할지는 따로 정한다(#44 범위 밖).
- manifest의 시드·시나리오 설정과 초기 상태의 연결은 여전히 보지 않는다(F10 리뷰 낮음 5).

### 다음 후보

- F12 E01 기준선 실험과 보고 (#13). F09·F10·F11이 모두 풀렸다. 모든 에피소드에 `verify_run()`을 돌리면 이번 수정으로 `policy_id`까지 맞는 기록만 집계에 들어간다.

## 2026-12-16 F12 E01 기준선 실험과 보고

이슈 #13 · PR #49 · 브랜치 `feature/16_e01-baseline` · 설계 `docs/design/F12-e01-baseline.md`

### 바뀐 구조

- `configs/experiments/e01_baseline.toml`(시드 1000~1029, 150 에피소드), `e01_pilot.toml`(시드 1000~1004, 25 에피소드). 이름과 시드 수 말고는 같다(테스트로 고정).
- `docs/EXPERIMENTS.md` 새 문서: E01 결과, 쌍 비교, 보조 결과, 관찰, 한계(파일럿 포함).
- `tests/integration/test_e01_baseline.py`: T-F12-01(두 프로세스 재현성), T-F12-02(문서의 표·README 핵심 수치와 CSV 대조), 전 에피소드 `verify_run()`, "관찰"·파일럿 수치 대조, 파일럿 설정 비교.
- README: E01 결과 절, 현재 상태, 배운 점. `src/`는 바꾸지 않았다.
- PLAN: §13 Phase 3 "30개 시드 기준 Random/Greedy 비교 결과 저장", §14.2 "외부 LLM 없이 전체 MVP 테스트가 실행된다", §17 전체를 체크했다(아래 점검).

### 결과

- `GGG` − `RRR`: team_score +12.67(8승 21무 1패, p = 0.039), 탈출률 +0.078. 가설과 같은 방향이지만 Greedy도 91%가 탈출하지 못했다. 수치와 해석은 `docs/EXPERIMENTS.md`가 기준이다.
- 병목은 탈출구 찾기다. `GGG` Agent 90명 중 76명이 탈출구를 한 번도 보지 못했다.

### 결정과 이유

- 설정을 먼저 커밋(`84c8d35`)하고 깨끗한 작업 트리에서 실험했다. manifest의 `git_commit`만으로 코드를 되찾을 수 있다(`git_dirty` false). PR을 squash 머지하면 이 커밋은 develop 이력에 남지 않는다. `src/`와 `configs/resource_race.toml`은 develop `76fffd3`과 같다.
- 문서 대조 테스트는 저장된 CSV가 아니라 다시 돌린 실험을 쓴다. `runs/`는 커밋하지 않기 때문이다. 정책·엔진·설정을 바꾸면 이 테스트가 실패하고, 그때 E01을 다시 돌려 문서를 고친다. 전체 테스트가 약 12초 늘었다.
- `RGG`의 n은 30(시드)이다. 설계의 분석 단위대로 회전 3개를 평균한 값으로 SD와 중앙값을 냈다. 실행 로그의 lineup 표는 에피소드 90개 기준이라 평균만 같다.
- 탈출구 목격 수치는 결과를 본 뒤 찾은 것이라 문서에서 가설 검정과 구분했다.

### MVP 완료 정의 점검 (PLAN §17)

| 항목 | 근거 |
|---|---|
| 네트워크/API 키 없이 실행 | `sandbox-exec`로 네트워크를 막고(같은 조건의 curl은 실패) API 키 환경 변수 없이 `uv run --offline pytest` 858 passed |
| 20 × 20, Agent 3개 독립 행동 | `resource_race_01.txt`, Agent별 정책 인스턴스·난수(F06·F07), 정책 격리 테스트 |
| 이동·부분 관측·수집·에너지·탈출·종료 | F03~F05 테스트와 불변식 테스트, E01 기록 20,715 Tick 검증 |
| Random·Greedy 교체 | `run --policies`, 실험 lineup |
| 시드 반복과 결정론 검증 | T-F12-01, `replay` |
| GUI 관찰과 Tick 제어 | F11. 화면 없는 테스트와 스크립트로 넣은 키 입력으로 확인했다. 사람이 직접 조작한 확인은 아직 없다 |
| 결과 저장과 리플레이 | F08·F10. 이번에 새 clone에서 `run` → `replay` 통과 |
| 30개 시드 기준선 실험과 분석 | `docs/EXPERIMENTS.md` E01 |
| README 설치·실행·테스트·제약 | 새 clone에서 README의 설치(`uv sync`에 `--python`으로 3.12 지정)·`run`·`replay`·E01 명령 실행 |

### 실행 명령과 결과 (이 Mac, `UV_PYTHON_DOWNLOADS=never`, `.venv` = Python 3.12.14)

```text
uv run python -m mas_sandbox experiment --config configs/experiments/e01_pilot.toml
                                 → 25 에피소드, 실패 0, 0.8초
uv run python -m mas_sandbox experiment --config configs/experiments/e01_baseline.toml
                                 → 150 에피소드, 실패 0, 4.3초
verify_run() 전체                 → 파일럿 25개(3,412 Tick)·본 실험 150개(20,715 Tick) 불일치 0
새 clone에서 README 명령           → agents.csv 450줄이 latency 열을 빼면 본 실험과 같음
uv run pytest                    → 858 passed (849개에서 9개 늘었다)
uv run ruff check . / ruff format --check . / mypy src / mypy --strict tests → 오류 없음
Python 3.14.7 임시 venv            → 857 passed, 1 failed (#48, develop 76fffd3에서도 같은 실패)
```

- 독립 코드 리뷰(code-reviewer 에이전트, 의견만, 차단 0·중간 1·나머지 낮음)를 반영했다. 리뷰어는 프로젝트 지표 코드를 쓰지 않고 events에서 문서의 모든 수치를 다시 계산해 일치를 확인했다.
  - 중간: "탈출구 위치 기억으로 얻을 몫은 작아 보인다"는 근거보다 센 해석이었다. 6명이 모두 탈출하면 탈출률이 8.9% → 15.6%다. 상한 수치로 바꿨다.
  - 낮음(반영): "조건에서 본 Agent는 거의 모두 탈출"이 규칙에서 자동으로 나오는 비율임을 밝힘, 병목의 근거를 82명 중 76명으로, 탈출구 위치별 편차를 한계에 추가, 테스트가 문서의 E01 절만 보게 하고 대조 범위를 파일럿·좌석차·README 승/무/패·p까지 넓힘.
  - 반영하지 않음: 차이의 구간 추정. 설계의 보고 항목이 아니고 값이 0에 몰려 있어 방법부터 정해야 한다. 일부 서술 수치(시드 1028, 20,715 Tick 등)는 테스트로 고정하지 않았고 리뷰의 재계산으로만 확인했다.

### 알려진 문제

- Python 3.14에서 4300자리 넘는 정수의 검증 메시지 문구가 달라 테스트 1개가 실패한다(#48). 판정과 종료 코드는 맞다. #46에서 더한 테스트이고, 그때 3.14로 확인한 기록은 없다.
- 무승부가 많아(30개 중 21개) 부호 검정의 검정력이 낮다. 탈출률이 낮은 설정에서 정책끼리 비교할 때(E02 등) 같은 문제가 생긴다.

### 다음 후보

- #48 수정(작은 버그).
- Phase 4(F13) 시작 전에 무엇을 먼저 실험할지 정한다. F12 설계는 "탈출구 위치만 기억하는 Greedy"(E01b)를 후보로 들었지만, `GGG`에서 기억이 직접 도울 수 있는 Agent는 최대 6명(90명 중, 탈출률 8.9% → 15.6%)이고 76명은 탈출구를 본 적이 없다. 시야에 목표가 없을 때의 탐색(예: 안 가 본 칸 우선)도 함께 후보로 둔다. 확인은 보류 시드 9000번대로 한다.
- D09(점수 가중치 재검토, PLAN §19)의 조건 "기준선 실험 결과 확보"가 충족됐다.

## 2026-12-23 RH-03·04 연구 에이전트 지침

로컬 feature/17_research-harness. AGENTS.md와 CLAUDE.md에서 docs/agent/research.md 및 공통 연구 스킬 5종으로 연결했다. Codex와 Claude에서 각 5개를 확인했다. sh scripts/ci.sh 회귀 1,389건, CO-07 재집계와 CO-08 제외 검증 통과. 모델 학습과 공개 배포는 수행하지 않았다.

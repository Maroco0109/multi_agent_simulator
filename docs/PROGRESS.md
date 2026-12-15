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

이슈 #2 · PR (생성 후 기록) · 브랜치 `feature/03_core-model` · 설계 `docs/design/F01-core-model.md`, DD-01·02·11~15·18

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

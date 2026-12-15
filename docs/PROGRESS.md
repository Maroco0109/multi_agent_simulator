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
- DD-27 옵션을 확정한 계획 보완 PR #16은 머지되지 않고 닫혀 있다. 이 구현은 #16의 내용을 따랐지만, develop의 `DECISIONS.md` DD-27과 F00 문서에는 아직 그 보완이 없다.

### 다음 후보

- F01 도메인 모델과 결정론 키트 (#2). F00이 develop에 머지되면 시작할 수 있다.

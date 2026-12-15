# F00 — 프로젝트 부트스트랩

Phase 0 · 의존: 없음 · PLAN §13 Phase 0, §18

## 목적

새 환경에서 의존성을 설치하면 `python -m mas_sandbox --help`와 최초 테스트가 바로 실행되는 최소 저장소를 만든다.

## 범위

포함
- `pyproject.toml`(src 레이아웃, 패키지 `mas_sandbox`, 배포 이름 `mas-sandbox`), `uv.lock`
- 개발 의존성 그룹: pytest, ruff, mypy. 설정은 `pyproject.toml` 한곳에 둔다.
- `src/mas_sandbox/__init__.py`(`__version__`), `__main__.py`, `cli.py`(argparse, `--help`, `--version`)
- smoke test, README의 설치·실행·테스트 절, `docs/PROGRESS.md` 첫 항목

범위 밖
- 시뮬레이션 코드 전부 → F01부터
- `run`/`replay`/`experiment` 하위 명령 → 각각 F07/F10/F09에서 실제 동작과 함께 추가한다. 동작하지 않는 명령을 도움말에 미리 노출하지 않는다.
- Pygame → F11, LLM·RL·DB → Phase 5 이후

저장소 루트는 현재 폴더(`multi_agent_simulator/`)다. PLAN §11의 `multi-agent-sandbox/`는 이름 예시이므로 하위 폴더를 새로 만들지 않는다.

## 구현 단계

1. 환경 확인: `/opt/homebrew/bin/python3.12 --version`, `uv --version`을 실행한다. → 완료: 출력이 PROGRESS.md "환경" 항목에 그대로 적혀 있다.
2. uv 확보: DD-27의 기본안(사용자 설치) 또는 대체안(`.tools/`)을 적용한다. → 완료: `uv --version`(또는 `.tools/bin/uv --version`)이 버전을 출력한다.
3. 패키지 골격: `uv init --package`의 결과를 바탕으로 `pyproject.toml`을 만들고 `requires-python = ">=3.12"`, 개발 인터프리터 3.12(DD-27)를 지정한 뒤 개발 그룹에 pytest·ruff·mypy를 넣는다. → 완료: `uv sync`가 성공하고 `uv.lock`이 생겼다.
4. 도구 설정: ruff(규칙 `E,F,I,B,UP`, line-length 100, target py312), mypy(`src/mas_sandbox`에 strict), pytest(`testpaths = ["tests"]`). → 완료: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`가 오류 없이 끝난다.
5. CLI: `__main__.py`는 `cli.main()`을 호출하고 반환값을 종료 코드로 쓴다. → 완료: `uv run python -m mas_sandbox --help`가 종료 코드 0으로 끝난다.
6. smoke test 작성: 아래 인수 테스트. → 완료: `uv run pytest`가 통과한다.
7. README의 설치·실행·테스트 절과 PROGRESS.md를 갱신한다. → 완료: 아래 T-F00-05를 실제로 실행해 확인했다.

## 인수 테스트

| ID | 검증 | 기대값 |
|---|---|---|
| T-F00-01 | `main(["--help"])` | `SystemExit(0)`, 출력에 `mas_sandbox` 포함 |
| T-F00-02 | `main(["--version"])` | 출력이 `mas_sandbox.__version__`과 같음 |
| T-F00-03 | `main(["--no-such-flag"])` | `SystemExit(2)` |
| T-F00-04 | `python -m mas_sandbox --help`를 하위 프로세스로 실행 | 종료 코드 0 |
| T-F00-05 | 저장소를 임시 폴더에 `git clone`한 뒤 README의 설치 명령과 `uv run pytest` 실행 | 네트워크로 패키지를 받는 것 외에 추가 조작 없이 통과 |

## 완료 기준

PLAN Phase 0 완료 기준(새 환경 설치 후 CLI 도움말과 최초 테스트 정상 실행)을 T-F00-05로 확인했고, PLAN §13 Phase 0 체크박스를 체크했다.

## CLI 규약 (이후 기능이 따름)

- 종료 코드: `0` 성공, `1` 실행 중 실패(시뮬레이션 예외, 검증 불일치, 실패한 에피소드 포함), `2` 사용법·입력·설정 오류.
- 오류 메시지는 stderr로, 무엇이 틀렸고 허용 값이 무엇인지 함께 출력한다.
- 하위 명령은 `cli.py`의 argparse subparser로 추가하고, 실제 처리는 해당 모듈 함수에 둔다(`cli.py`에는 인자 해석과 출력만).

## 위험·미결정

- uv를 사용자가 설치하지 않으면 2단계가 `.tools/` 대체안으로 진행된다. 그 경우 README에는 일반 사용자 기준(uv가 있다고 가정한 명령)을, PROGRESS.md에는 이 Mac에서 실제로 쓴 명령을 적는다.

# PF-04 데모 검증 기록

데모를 확인하려면 [플레이그라운드 안내](demo/README.md)를, 검사 범위를 확인하려면 [포트폴리오 계획](PORTFOLIO_PLAN.md#검증표)을 참고한다.

## 검증 대상

기준 커밋은 `c0b020113a6ad1e62356f382840915e74c90dc81`이다. `feat/pf-04-reproduction-guide` 작업 트리에서 PF-02·03 미커밋 파일 17개 중 15개의 바이트가 유지됐고, 두 안내서는 PF-04에 맞게 갱신했다. 리플레이 단위 검사 두 사례를 추가했다. 끝의 **작업 트리 지문**으로 실제 검증 입력을 식별할 수 있다. 이 기록과 임시 파일은 지문에서 제외했다.

검증은 macOS 27.2.1 arm64, uv 0.13.15, Python 3.12.14, Node.js 24.19.0과 Pygame 2.5.8에서 실행했다. 아래 명령은 저장소 루트 기준이다.

## 단위 검사와 엔진 대조

| 검사 | 실행 명령 | 판정과 관찰 |
|---|---|---|
| 기록, 경계, 빌드 제약 | `uv run --frozen pytest -q tests/unit/test_portfolio_replay.py tests/unit/test_build_pages.py` | 통과, 22건. 잘못된 정책·시드·해시·명령 거부. 최종 FM/F-11은 각각 150점, 방문 기억 PPO는 0점. Python 엔진으로 모든 관측·제출 명령·적용 행동·점수를 다시 계산했다. |
| PF-01 생성물 | `uv run --frozen python scripts/portfolio_replay.py --check` | 통과. 동봉된 `portfolio-replay.js`와 재생성 결과의 바이트가 일치했다. |
| PPO 개입 기록 | `uv run --frozen python scripts/ppo_replay.py --check` | 통과. 학습 시드 11, 환경 시드 610200의 기존 개입 13건과 재생성 결과가 일치했다. |
| Python과 JS 경기 계산 | `uv run --frozen python scripts/ci_demo.py --check --browser` | 통과. 60개 맵·시드 조합에서 팀 프레임 15,833개 일치. Node로 실행한 계산 대조다. |
| 공통 경기 JS 재생 | `node scripts/check_portfolio.cjs` | 통과. Python에서 확인한 동일 바이트를 읽어 두 대결의 상태·명령·점수와 FM 중복 포함 명령 1,314건을 검사했다. 종료 후 가짜 명령 0건. PPO 첫 틱 2번의 자발적 대기와 F-11의 98번째 명령에서 2번의 충돌 대기를 구별했다. |
| 전략과 공동 운송 | `node scripts/check_pf03.cjs` | 통과. F-11의 1회차·4회차, 정상 71틱·이탈 43틱과 기본 상태, 해시 이동, 조작을 DOM 모형에서 확인했다. |
| 참조와 필수 파일 | `uv run --frozen python scripts/ci_assets.py` | 통과. 최종 문서 기준 로컬 참조와 필수 파일 887개를 확인했다. 이 검사는 파일 경로까지 확인한다. |
| 정적 검사 | `uv run --frozen ruff check tests/unit/test_portfolio_replay.py`, `uv run --frozen ruff format --check tests/unit/test_portfolio_replay.py`, `uv run --frozen mypy` | 통과. 변경한 테스트의 린트·형식과 소스 80개 파일의 타입 검사에 문제가 없었다. |

팀과 개인의 첫 차이는 두 팀에서 동시에 활동하는 같은 ID의 **제출 명령**만 비교한다. Python 재생성 결과에서 계산한 값과 JS의 기대값이 모두 일치했다. 아래 틱은 행동 직전 상태이므로 85틱에서 보는 명령은 86번째다.

| 대결 | 팀 | 에이전트 1 | 에이전트 2 | 에이전트 3 |
|---|---|---|---|---|
| FM 대 F-11 | 85틱, 2번 | 94틱 | 85틱 | 차이 없음 |
| FM 대 방문 기억 PPO | 0틱, 1번 | 0틱 | 0틱 | 0틱 |

## Pygame 실행

```sh
tmp=$(mktemp -d)
uv run --frozen python -m mas_sandbox run --scenario resource_race --seed 42 --policies greedy,frontier_memory_greedy,planner --out "$tmp/runs"
# RUN_DIR에는 바로 위 명령이 출력한 경로를 지정한다.
uv run --frozen python -m mas_sandbox replay "$RUN_DIR"
```

| 검사 | 실행 대상 | 판정과 관찰 |
|---|---|---|
| 새 기록과 체크섬 | 위의 `run`과 `replay` | 통과. 시드 42, 160틱, Greedy·기본 FM·Planner 순서로 0·70·0점. 초기와 160틱을 검증했다. 최종 체크섬은 `58e65c96bd74551643c03ba291f92ee598b2c5a2648480b62cbfb2ae6eaf8200`이다. |
| 동봉 기록 비교 | `uv run --frozen --extra viewer python scripts/compare.py` | SDL dummy에서 그림 갱신 2회와 정상 종료. 기본 평가 시드 9000으로 시작했다. |
| 새 기록 화면 재생 | `uv run --frozen --extra viewer python -m mas_sandbox replay "$RUN_DIR" --view` | SDL dummy에서 그림 갱신 2회와 정상 종료. 위에서 검증한 시드 42 기록을 열었다. |
| 실시간 화면 | `uv run --frozen --extra viewer python -m mas_sandbox run --scenario resource_race --seed 42 --policies greedy,frontier_memory_greedy,planner --view` | SDL dummy에서 그림 갱신 2회와 정상 종료. 0틱에서 열어 진행 전 종료했다. |

아래 검사는 첫 실제 `pygame.display.flip()` 호출 뒤에 `pygame.QUIT` 이벤트를 넣고, 화면 크기·정상 종료·디스플레이 해제를 확인한다. 데스크톱에서 사람이 경기 진행을 조작하는 검사는 남아 있다.

<details>
<summary>Pygame 화면 갱신 검사 명령</summary>

위에서 기록 경로를 지정한 같은 셸에서 실행한다.

```sh
(
set -e
export SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
for mode in compare replay live; do
uv run --frozen --extra viewer python - "$mode" "$RUN_DIR" <<'PY'
import runpy,sys,signal
signal.alarm(30)
from mas_sandbox.viewer.pygame_viewer import pygame
mode, path = sys.argv[1:]
real_flip = pygame.display.flip
frames = []
def observe():
    real_flip()
    if not frames:
        pygame.event.post(pygame.event.Event(pygame.QUIT))
    frames.append(pygame.display.get_surface().get_size())
pygame.display.flip = observe
try:
    if mode == 'compare':
        sys.path.insert(0, 'scripts')
        sys.argv = ['scripts/compare.py']
        runpy.run_path(sys.argv[0],run_name='__main__')
    else:
        args = ['replay',path] if mode=='replay' else ['run','--scenario','resource_race','--seed','42','--policies','greedy,frontier_memory_greedy,planner']
        sys.argv = ['mas_sandbox',*args,'--view']
        runpy.run_module('mas_sandbox',run_name='__main__')
except SystemExit as exit:
    if exit.code not in (0,None): raise
assert frames and not pygame.display.get_init()
print(mode,len(frames),frames[0],pygame.version.ver)
PY
done
)
```

</details>

## 전체 CI와 공개 전 빌드

`sh scripts/ci.sh` 종료 코드 0. 잠금 환경 동기화, Ruff, mypy와 회귀 검사 1,816건을 통과했다. `tests/unit/test_si_audit.py`의 로컬 ADV-07 산출물이 필요한 1건은 건너뛰었다(테스트 339.76초). Node 검사와 Python·JS 계산 대조를 실행했다. CO-08 재생 프레임 346개와 이관 검사의 제외 배치 60개·720판·개발 실행 2건도 확인했다. 문서 작성 중 CI가 검사한 로컬 참조와 필수 파일은 872개였고, 최종 문서에서 자산 검사를 다시 실행해 887개를 확인했다.

```sh
set -e
site=$(mktemp -d)
uv run --frozen python scripts/build_pages.py "$site/multi_agent_simulator"
PYTHONPATH=scripts uv run --frozen python -c 'from ci_assets import PAGES_FILES; print(*sorted(PAGES_FILES), sep="\n")' > "$site/expected"
(cd "$site/multi_agent_simulator" && find . -mindepth 1 -print | sed 's|^./||' | LC_ALL=C sort) > "$site/actual"
diff -u "$site/expected" "$site/actual"
(cd docs/demo && xargs shasum -a 256 < "$site/expected") > "$site/SHA256SUMS"
(cd "$site/multi_agent_simulator" && shasum -a 256 -c "$site/SHA256SUMS")
```

로컬 빌드 통과. 새 출력의 25개 파일이 허용 목록과 정확히 일치했고 25개 SHA-256이 원본과 같았다. 합계 5,214,096바이트로 상한 8,388,608바이트 이하다. 허용 목록 밖 파일은 0개였다. 원시 로그, 모델 체크포인트, 지문 파일은 빌드 결과에 포함되지 않았다. 임시 상위 디렉터리의 `SHA256SUMS` 자체의 SHA-256은 `ca5bcf1d3bf9d9633bf696e65bad223551954bf389b59f5dbb2d24d06e93b1e9`다. 전체 지문은 아래에 보존했다.

## 로컬 브라우저

빌드 상위 디렉터리를 Python `ThreadingHTTPServer`로 `127.0.0.1:65231`에 열고 인앱 브라우저의 새 탭에서 `/multi_agent_simulator/`를 확인했다. 검증 서버는 종료했다. 첫 명령은 전체 데모 주소를 출력한다. 두 번째 명령을 쓰면 출력된 주소에 `/multi_agent_simulator/`를 붙여 연다.

```sh
.venv/bin/python -B -u -c 'import http.server, os, sys; os.chdir(sys.argv[1]); http.server.ThreadingHTTPServer.request_queue_size = 128; server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler); print("http://127.0.0.1:%d/multi_agent_simulator/" % server.server_port); server.serve_forever()' "$site"
# 또는 임의 포트에 같은 경로를 제공하는 표준 CLI
uv run --frozen python -m http.server 0 --bind 127.0.0.1 --directory "$site"
```

| 조건 | 판정과 관찰 |
|---|---|
| HTTP 1280×900 및 375×840 | 두 너비에서 Enter와 클릭으로 85→86→85틱, 1번의 첫 차이 94틱, 팀의 첫 차이 85틱을 확인했다. PPO의 첫 차이 0틱, 끝 180틱과 처음 0틱, PPO 개입 77→85틱 이동과 13건 표시, 자유 실행 복귀와 모드별 위치 복원이 동작했다. 분기형 시드 42를 새로 적용하면 0틱에서 시작해 160 대 120으로 끝났다. 관찰한 가로 넘침·버튼 가림과 탭의 경고·오류는 0건이었다. |
| HTTP 1280×900 추가 입력·링크 | 분기형 시드 0은 100 대 120, 2147483647은 170 대 130을 표시했고 새 적용은 각각 0틱에서 시작했다. 2147483648, −1, 1.5, 빈 값은 마지막 유효 경기의 1틱 상태를 유지했다. 전략 실험실의 1회차·4회차와 공동 운송의 정상 71틱·이탈 43틱 링크를 열고 뒤로·앞으로 이동했다. |
| 오프라인 안내의 HTTP 경로 | `python3 -m http.server 0 --bind 127.0.0.1 --directory docs/demo`에서 출력한 `127.0.0.1:49694/`를 열었다. 375×840에서 0·42·2147483647의 점수가 빌드와 같았고 잘못된 입력 네 가지는 1틱과 점수를 유지했다. 1280×900에서 새로고침하면 85틱과 최종 점수 150 대 150이 표시됐다. 경고·오류 0건. 서버는 종료했다. |
| 직접 `file://` 열기, 새 프로필, 실제 터치 | 미검증. 인앱 브라우저 정책이 `file://`를 막았으며 새 탭과 좁은 뷰포트만 사용했다. Node와 자산 검사는 파일 참조와 계산의 보조 근거다. |
| 외부 모델 호출 | 정적 빌드의 HTML 로컬 참조 19건(고유 16개)은 모두 허용 목록에 있었다. HTML·JS·CSS 정적 검색에서 `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `sendBeacon`, `api.openai.com`, 로컬 포트 `11434` 호출 흔적은 0건이었다. 네트워크 요청 전수 캡처는 미실행으로 실제 호출 건수는 미검증이다. |

남은 브라우저 확인은 새 프로필에서 파일 직접 열기와 로컬 하위 경로를 375px·1280px로 각각 열어 같은 동작을 반복하는 것이다. 터치가 있는 환경에서는 모드·상대·틱 버튼과 시드 적용을 터치로 조작한다. 두 너비에서 경계·잘못된 입력과 전략·협력 링크를 대조하고, 개발자 도구의 네트워크 기록에서 파일 출처와 모델 호출 여부를 확인한다.

## 배포 후 확인 절차

공개 페이지 접속과 배포 후 지문 확인은 미실행이다. 별도로 승인받아 실행하는 경우 실제 배포 SHA를 먼저 확인하고 그 커밋에서 위 빌드 명령으로 새 `expected`와 `SHA256SUMS`를 만든다. 그 SHA가 배포된 공개 하위 경로를 `PUBLIC_BASE`에 마지막 슬래시 없이 넣는다.

```sh
set -e
download=$(mktemp -d)
while IFS= read -r name; do
    curl --fail --silent --show-error --location "$PUBLIC_BASE/$name" --output "$download/$name"
done < "$site/expected"
(cd "$download" && shasum -a 256 -c "$site/SHA256SUMS")
```

세 모드와 전략·협력 실험실 링크를 공개 주소에서 다시 연다. 파일 확인이나 핵심 비교가 실패하면 해당 변경을 되돌리는 PR로 직전 정상 데모를 복원하고, 복원된 배포 SHA에서 빌드·전수 대조와 주요 링크 검사를 반복한다.

## 정적 파일 지문

경로는 `docs/demo`와 빌드의 `multi_agent_simulator/` 내부 기준이다.

```text
6e0056aec120219dd25a6328f0a562aef7a50279d07007032759f881c538e05f  co08-data.js
8f609683c3de420b4805868302cf27468904c6f4621e6d03cefab5fea0e15be5  co08.html
1389111bf4f4bf7d14c9b4c5c491af423ebee046611dc9b0b2ede31b558dd306  co08.js
04b751da9d2f75cb31eeda6f988ffe371a026cb22678439c42a352516b2f444c  co08.mp4
e2260e9be0cc34bc7993bf811ae22a3e4b9641dbb55f6a61a9e8932986da786c  demo.css
62ca3524ae305d1c3157f969211d887e4161a1b15ccd05d40759933970713b2e  demo.js
3d3035712289e838811cb578343bbad4fba12370d748644541d7bc35dba41b8a  icon.svg
6ae052fb80b80f9f5961a6d8a1e9fe9836fd6f4a579f611f8bf1c9b8a10c67bc  index.html
2cca27ead170a6beed1df47f1547a7381a42625a087eaca1d6a1167416e34a50  overview.mp4
6bc2a54182b253261712b033c6f600f0ef50847d5cbcf48dd8f5861f5edd2bc4  policy.js
364258d29777fd310a7d2622b76d6c07c016706081c49a21bdcfa1fc45475363  portfolio-replay.js
10571a86269b59e80a40aa2391defc11d70fb338aa99867e17a7c36ea988d7f9  portfolio.js
c0c88fd79f4279db43db9d6b68f0868c5c0dcceec566d4e9e62d198456ec0822  ppo-replay.js
8987eccd3754c7e11313b4d26b66e5f1c67da12c67de23f6c8c15b6324d85a80  ppo.js
3a7c5b8c28d450c0dad8b6a0d9eee2ae99cf2ff7ac8bfcded03d6e61995a944b  preview.gif
346f6b64a425599025002f448ff6b0022c2a13fb3979f3a3bf56655525cd295a  replay-data.js
f584551fa43bef807d6d8a84931852f20bfb1656180df266657a48d4b4918695  rl11.mp4
132d9d68e783be6034e24313a08577b344416f71c46dd91952a039b20a03d69e  si07-data.js
017a7184247c5ed891905c5d848e7c5033101dd84ea35dae2765720864d05610  si07-failure.mp4
664f3aa7a87bfe7210025f022029f7010b72624d567b31d8838537b51af52d70  si07-success.mp4
f77c16b435c5bc34aac8c407d941f4d440333edb75d9ebe91618d3c71e103f8f  si07.css
da7e5b0063af05b7d73fc3e184b675fd18ef8964e231336b514b91bc9256b958  si07.html
628ebddb9057b9b642127b9b1bbeff8302f05307540ae83f90b39dffd64b3f52  si07.js
6571c4c7c3f09513f9ce1802a44ad430db5c83a9fee636d918e68784dd8dffd4  simulation.js
e8ca1ec90d8550398e1faf3610dc983f2099158539f342bb5f960203a31eaadc  world.js
```

## 작업 트리 지문

기준 커밋과 비교한 변경 및 추적 전 파일 18개다. 추후 커밋한 작업본에서도 이 기록의 기준 커밋에 대해 같은 목록을 확인할 수 있다.

```sh
base=c0b020113a6ad1e62356f382840915e74c90dc81
{
    git diff --name-only "$base"
    git ls-files --others --exclude-standard
} | LC_ALL=C sort -u | awk '$0 != "docs/PORTFOLIO_VERIFICATION.md"' | xargs shasum -a 256
```

```text
3732b461b5e371db251261b8feae0b824c8de2eb9be6e7ab051f89b9578c4a33  README.md
a7e2952ce9a0ad38ca5abb7530a8599fd0f4fa72059e5d1fef0e8505ee8f0ffa  docs/demo/README.md
8f609683c3de420b4805868302cf27468904c6f4621e6d03cefab5fea0e15be5  docs/demo/co08.html
1389111bf4f4bf7d14c9b4c5c491af423ebee046611dc9b0b2ede31b558dd306  docs/demo/co08.js
e2260e9be0cc34bc7993bf811ae22a3e4b9641dbb55f6a61a9e8932986da786c  docs/demo/demo.css
62ca3524ae305d1c3157f969211d887e4161a1b15ccd05d40759933970713b2e  docs/demo/demo.js
6ae052fb80b80f9f5961a6d8a1e9fe9836fd6f4a579f611f8bf1c9b8a10c67bc  docs/demo/index.html
10571a86269b59e80a40aa2391defc11d70fb338aa99867e17a7c36ea988d7f9  docs/demo/portfolio.js
da7e5b0063af05b7d73fc3e184b675fd18ef8964e231336b514b91bc9256b958  docs/demo/si07.html
628ebddb9057b9b642127b9b1bbeff8302f05307540ae83f90b39dffd64b3f52  docs/demo/si07.js
443821a0fc730d8c0cadd2405781429a5c4dd1c3e3e01a85ac2236576841aa3c  docs/experiments/40-playground.md
f453e0245411bad316548eac436ed846243ee3c877ed96b2716f6d51ff8a0d3a  scripts/check_pf03.cjs
5858c376c75304d11708d55220299a2ff370b48fcdbe5b19ecf7cccf9638b1b3  scripts/check_portfolio.cjs
e06a360ca8109f0efa6eaa9c72baa8f62c20f16a20c47c51a8b02d5cd6fe74a9  scripts/ci.sh
fbf83cd10e1061645dfe65236394eb548407dc567197007390a6d9c05f640913  scripts/ci_assets.py
46004a0cb8ea3c12425d86ddb8fac3e1c8ea967ac65697565dd79cb383a693ec  tests/unit/test_build_pages.py
a2035da2b9a2f916c6adc1e82dbbf55db0b59ad486dc38cb344052ed20a35d8d  tests/unit/test_pf03_evidence.py
9173918102a0d71e3fb22e90d0fc56b03561ca16c343ad5e9993159595309972  tests/unit/test_portfolio_replay.py
```

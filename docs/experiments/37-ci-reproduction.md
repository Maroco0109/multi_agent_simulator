# CI-03 · 공개 실험 재현 검사

2026-12-22 · [4.5차 계획](../FOURTH_HALF_ADVANCED_PLAN.md) · [공통 실행기](../../scripts/ci.sh) · [GitHub Actions](36-ci-actions.md)

## 무엇을 검사하는가

| 대상 | 정상 조건 | 실패를 확인하는 방법 |
|---|---|---|
| [README 시드 42](../../README.md) | CLI에서 greedy·frontier_memory_greedy·planner 순서로 실행해 160틱, 점수 0·70·0, [기준 체크섬](35-ci-environment.md)을 대조한다. | [통합 테스트](../../tests/integration/test_replay_runs.py)가 pytest 임시 폴더에 기록한 뒤 다른 해시 시드의 프로세스로 전체 틱을 검증한다. 이어 2틱의 체크섬만 바꾸고 첫 불일치와 종료 코드 1을 확인한다. |
| [비교 뷰어](../../tests/unit/test_demo.py) | 가상 화면에서 동봉된 시드 9000과 9015를 렌더링한다. | 실제 이벤트 루프에 키를 보내 F로 120틱 이동, 2번 선택, 시야·경로 전환, 왼쪽 화살표로 119틱 이동, 초기화, 재생과 종료를 검사한다. 두 번째 맵에서 오른쪽 화살표로 1틱을 확인한다. |
| [문서와 공개 자산](../../scripts/ci_assets.py) | README와 docs의 Markdown 인라인 링크, 데모 HTML·CSS의 로컬 참조, JS의 영상·이미지 파일명 및 필수 파일을 확인한다. | [임시 사이트 테스트](../../tests/unit/test_ci_assets.py)가 문서·그림·영상 누락과 빈 manifest, 없는 경기 기록을 거부하는지 확인한다. |
| [테스트 제외 정책](../../scripts/ci_report.py) | 로컬 원본이 없을 때 ADV-07 감사 1건만 허용한다. | [JUnit 회귀 테스트](../../tests/unit/test_ci_report.py)가 다른 테스트·사유·중복 제외 등을 거부한다. |
| SI·MM | [SI 실험실 데이터](../../scripts/si_demo.py)를 재구성하고 [MM 공개 시연](34-mm-demo.md)을 임시 DB에서 실행한다. | 기존 --check 명령이 공개 결과와 대조한다. 예제 갱신은 검사와 분리한다. |

## 로컬 재현

저장소 루트에서 uv 0.13.15로 실행한다. 아래 첫 명령은 전체 검사를 실행하며 이후 명령은 실패 원인을 나눠 볼 때 사용한다.

```sh
sh scripts/ci.sh
uv run --frozen python scripts/ci_assets.py
uv run --frozen pytest -q tests/integration/test_replay_runs.py -k another_process
uv run --frozen pytest -q tests/unit/test_demo.py tests/unit/test_ci_assets.py tests/unit/test_ci_report.py
uv run --frozen python scripts/si_demo.py --check
uv run --frozen python scripts/mm_demo.py --check
```

검사 중 기존 runs나 공개 원본을 수정하지 않는다. 출력되는 참조 건수에는 같은 파일의 반복 참조가 포함된다. 외부 URL 응답, 문서 내 제목 앵커, 영상 디코딩과 브라우저 레이아웃은 검사하지 않는다. 실제 브라우저에서의 시연은 CI-04~05에서 확인한다.

## 검증 결과

macOS Python 3.12.14에서 f9242ea의 새 클론에 CI-03 코드를 적용했다. 로컬 실험 원본 없이 pytest 1,225개 통과, ADV-07 감사 1개 제외였다. 원본이 있는 작업 폴더에서는 1,226개 모두 통과했다. 두 환경에서 Ruff·mypy·SI·MM 검사도 통과했다.

문서 반영 후 로컬 참조와 필수 파일 496건을 확인했다. 별도 사본에서 si07-success.mp4를 제거하면 필수 파일 누락과 26-si-demo.md, si07.js의 참조 위치가 보고됐다. 체크섬 변조와 예상 밖 JUnit 제외는 임시 데이터로 검사했다. GitHub Ubuntu에서의 CI-03 결과는 후속 push에서 확인한다.

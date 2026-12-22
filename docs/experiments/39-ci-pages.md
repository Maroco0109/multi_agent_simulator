# CI-05 · GitHub Pages 배포

2026-12-22 · [4.5차 계획](../FOURTH_HALF_ADVANCED_PLAN.md) · [워크플로](../../.github/workflows/ci.yml) · [빌더](../../scripts/build_pages.py) · [브라우저 검증](38-ci-demo.md)

**[공개 데모](https://maroco0109.github.io/multi_agent_simulator/) 배포 완료.** 2026년 12월 22일 GitHub Actions를 배포 원본으로 설정하고 github-pages 환경의 배포 브랜치를 main으로 제한했다. [최초 배포 실행](https://github.com/Maroco0109/multi_agent_simulator/actions/runs/51011110402)과 [CI-06 인수 결과](../ADVANCED_04_5.md)에서 실제 배포 파일과 검증 결과를 확인할 수 있다.

## 실행 조건

| 이벤트 | 검사 및 빌드 | 업로드 및 배포 |
|---|---|---|
| main 또는 develop 대상 PR | 실행 | 생략 |
| develop 푸시, 수동 실행 | 실행 | 생략 |
| main 푸시 | 실행 | 같은 실행의 검사 통과 후 배포 |

기존 검사 작업은 읽기 권한으로 실행한다. [허용 목록](../../scripts/ci_assets.py)의 HTML·CSS·JS·GIF·MP4만 새 폴더에 복사한다. 원본 행동 기록, 매니페스트, 학습 파일과 DB는 제외한다. 비어 있는 파일, 심볼릭 링크, 하드 링크, 누락된 참조, 기존 출력 폴더는 거부한다. 8 MiB는 현재 산출물의 약 두 배로 잡은 프로젝트 자체 한도다.

배포 작업만 Pages 쓰기와 OIDC 토큰 발급 권한을 갖는다. main 푸시는 같은 동시 실행 그룹에서 순차 처리한다. 배포 직전에 현재 main SHA를 다시 조회해 오래된 실행의 배포를 차단한다. Actions는 커밋 SHA로 고정했다. [워크플로 보안 지침](https://docs.github.com/en/actions/reference/security/secure-use)과 [Actions 과금 기준](https://docs.github.com/en/billing/concepts/product-billing/github-actions)을 참고한다.

## 로컬 재현

저장소 루트에서 아래 명령을 실행하고 [하위 경로](http://127.0.0.1:8000/multi_agent_simulator/)를 연다. 새 출력 디렉터리만 사용한다.

```sh
root=$(mktemp -d)
uv run --frozen python scripts/build_pages.py "$root/multi_agent_simulator"
python3 -m http.server 8000 --bind 127.0.0.1 --directory "$root"
```

- 최초 빌드는 16개 파일, 3,894,048바이트였다. [회귀 테스트](../../tests/unit/test_build_pages.py)에서 허용 목록과 잘못된 입력을 검사한다.
- Chrome 375px와 1280px에서 첫 화면과 si07.html 직접 접속 및 새로고침, 시드 42 분기형의 160 대 120점, 한 틱 이동, 전략 롤백, 영상 4개와 GIF를 확인했다. HTTP 및 콘솔 오류가 없었다.
- 로컬에서 워크플로의 SHA 검사에 원격 main과 다른 SHA를 각각 넣어 통과와 차단을 확인했다. 두 진입 페이지의 다운로드 결과도 빌드한 파일과 일치했다.

## 첫 배포 및 장애 대응

1. main 푸시의 Publish demo 작업에서 실제 배포 URL을 확인한다. 배포 후 인증 없이 첫 화면과 si07.html을 받아 빌드 시점의 SHA-256과 비교한다. 캐시 반영 지연에 대비해 최대 10회 확인한다.
2. 로그인하지 않은 브라우저에서 실제 공개 URL로 위 시나리오를 반복한다. URL, SHA와 결과를 CI-06에 기록한다.
3. 빌드 실패 시 배포 작업이 생략된다. 배포 후 검사 실패 시 새 버전이 이미 공개됐을 수 있다. 공개 응답과 작업 로그를 확인하고 필요하면 직전 정상 파일을 복원하는 커밋을 main에 반영해 다시 검증한다. 자동 롤백은 수행하지 않는다.

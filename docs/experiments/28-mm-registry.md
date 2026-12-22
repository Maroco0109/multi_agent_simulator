# MM-02 · 모델 등록과 전략 복원

2026-12-22 · [4차 계획](../FOURTH_ADVANCED_PLAN.md) · [기준선](27-mm-baseline.md) · [저장소](../../src/mas_sandbox/registry.py) · [CLI](../../scripts/mm_registry.py) · [재개 검사](../../scripts/mm_resume.py)

**논리 모델 77개에 속한 128개 버전을 파일 66개로 보존했다.** 두 번째 등록에서 추가된 DB 행은 0개였다. 원본 76개는 MM-01 목록의 SHA-256과 모두 일치했다. SQLite 무결성 검사 결과는 `ok`, 외래 키 위반과 누락·손상·고아 파일은 각각 0건이었다.

| 종류 | 버전 수 | 고유 파일 수 | 복원 범위 |
|---|---:|---:|---|
| Q | 40 | 40 | 학습 재개 지원 |
| PPO | 15 | 15 | 12개 재개 지원, 구형 3개 추론 전용으로 분류 |
| 구형 Q | 3 | 3 | 원본 보존, 변환·활성화 차단 |
| 자기개선 전략과 고정 FM | 70 | 8 | 초기 19개와 승인 51개. 동일 파라미터는 파일을 공유하고 부모와 실험 이력은 분리 |

실제 파일 합계는 6,824,345바이트다. Q와 PPO의 등록 버전 v1은 저장 포맷 버전과 별개다. 기존 실험의 코드 커밋은 확인할 수 없어 미상으로 남겼다. 전략에는 정책 파라미터를 저장하고 제안에 사용된 로컬 모델 ID와 설정은 세션 메타데이터로 연결했다. LLM 가중치 복제나 추론 호출은 없었다.

## 복원 실험

- Q `q:D-11`은 임시 사본에서 5,000 → 5,001에피소드로 진행한 뒤 저장하고 다시 읽었다. 3틱, 상태 418개였다.
- PPO `ppo:none-11`은 CPU 업데이트 1회로 100,090 → 100,424틱, 952 → 956에피소드가 됐다. 가중치·Adam 상태·난수 상태를 다시 읽었다. 두 실험 모두 등록 파일 해시가 유지됐다. 이 검사는 각 종류의 대표 1개만 실행했으며 성능 향상을 평가하지 않았다.
- `si:F-11`의 활성 버전을 v3 → v2 → v3으로 바꾸고 각 파일을 읽어 기존 SI 승인 평가를 다시 실행했다. 점수 합계는 4,520 → 4,470 → 4,520이었다. 첫 v3과 마지막 v3의 파일 해시도 같았다. 이 점수는 최종 미공개 평가 결과와 구분한다.

## 로컬 재현

저장소 루트에서 기존 실험 원본과 PPO 환경을 사용한다. 기본 등록은 활성 버전을 바꾸지 않는다. 아래 전환 예시는 해당 DB에 이력을 남기므로 별도 실험 경로를 사용한다.

```sh
export PYTHONPATH=src:scripts OMP_NUM_THREADS=1
registry_demo() {
  runs/ppo-env/bin/python scripts/mm_registry.py runs/mm/mm-02-demo "$@"
}
registry_demo register
registry_demo register
registry_demo list
registry_demo verify-resume
for version in 3 2 3; do
  registry_demo activate si:F-11 "$version" --reason "복원 실험 v$version"
  registry_demo verify-strategy si:F-11
done
registry_demo show si:F-11
registry_demo history si:F-11
registry_demo audit
```

실측 DB는 `runs/mm/mm-02/registry.sqlite3`에 있다. 조회와 전환은 기본 가상환경에서도 가능하다. 활성 상태는 모델별 마지막 전환 기록으로 결정한다. 시뮬레이터의 기본 정책은 변경하지 않았다.

등록은 검증한 바이트를 같은 볼륨의 임시 파일에 쓰고 해시를 확인한 후 하드 링크로 게시한다. 기존 파일은 덮어쓰지 않는다. DB 트랜잭션 실패로 남은 파일은 `audit`의 `orphan` 목록에서 확인하고 원본으로 재등록할 수 있다. 손상된 파일은 자동으로 교체하지 않는다. DB와 파일을 함께 수정할 수 있는 공격자에 대한 인증 기능은 제공하지 않는다.

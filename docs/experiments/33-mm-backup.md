# MM-07 · 모델과 장기 기억 복원 실험

2026-12-22 · [계획](../FOURTH_ADVANCED_PLAN.md) · [측정값](33-mm-results.json) · [백업 도구](../../scripts/mm_backup.py) · [복원 검증](../../scripts/mm_restore_check.py)

서로 다른 DB에 있던 모델과 자기개선 기록을 함께 시험하기 위해 MM-05 공개 이력과 로컬 모델로 별도 레지스트리를 구성했다. 이 DB의 백업 전후 SHA-256이 같았고, 백업·검증·복원 명령이 출력한 스냅샷 요약도 일치했다. SQLite가 스냅샷을 만들 때 DB 헤더가 바뀔 수 있어 원본과 백업의 바이트 일치를 요구하지 않는다.

| 검사 | 결과 |
|---|---|
| SQLite 스키마 3 | DB 8,994,816바이트, 무결성 검사 통과, 외래 키 위반 0건 |
| 참조 파일 | 중복 제외 66개, 6,824,345바이트. 크기와 SHA-256 일치 |
| 모델 로더 | 공개 해시 대조 후 Q 40개와 PPO 15개 로드 성공. 구형 Q 3개 격리 유지 |
| 장기 기억 | 18개 세션의 경기 포함 이력 해시 일치. 결정 180건, 경기 19,800건, 회상 216건 |
| F-11 | 레지스트리 si:F-11 활성 v3 확인. replay/F-11 재개 시 step 11, 전략 [35, 3, 30, 0, 0], 완료 상태 유지. step 9에 기록된 검증 점수 합계 4,520점 |

기존 기록을 읽어 검증했다. 새 경기, 재학습, LLM 호출은 없었다. 이 결과는 복구 가능성을 보여주며 학습 성능을 측정하지 않는다.

## 로컬 재현

저장소 루트에서 기존 체크포인트와 PPO 환경을 사용한다. 아래 예시의 경로는 실행할 때마다 새 이름을 쓴다. 실제 측정에는 mm-07을 사용했다. 일반 레지스트리에는 아래 backup, verify, restore 세 명령만 적용할 수 있다. 마지막 검증 스크립트는 이 실험의 공개 모델 목록과 세션 구성을 요구한다.

```sh
set -e
export OMP_NUM_THREADS=1 PYTHONPATH=src:scripts
base=runs/mm/mm-07-demo
src="$base/source"
snap=runs/mm-backups/mm-07-demo
dst="$base/restored"
mkdir "$base"
.venv/bin/python scripts/mm_replay.py "$src" > "$base/replay.json"
cmp "$base/replay.json" docs/experiments/31-mm-replay.json
runs/ppo-env/bin/python scripts/mm_registry.py "$src" register
.venv/bin/python scripts/mm_registry.py "$src" activate si:F-11 3 --reason "MM-07 복원 검증"
.venv/bin/python scripts/mm_backup.py backup "$src" "$snap"
.venv/bin/python scripts/mm_backup.py verify "$snap"
.venv/bin/python scripts/mm_backup.py restore "$snap" "$dst"
runs/ppo-env/bin/python scripts/mm_restore_check.py "$dst"
.venv/bin/python scripts/mm_registry.py "$dst" history si:F-11
```

## 손상과 실패 처리

- 다른 쓰기 작업을 멈추고 실행한다. SQLite 쓰기 잠금을 유지한 채 온라인 백업과 참조 파일 복사를 수행한다. DB에 없는 잔여 파일은 제외한다. 복사 전에 runs/mm과 runs/mm-backups 합계 2GiB, 잔여 공간 20GiB 기준을 확인한다.
- 백업에는 registry.sqlite3, artifacts 디렉터리와 manifest.json이 들어간다. 백업을 직접 활성화하지 않고 새 경로나 빈 디렉터리에 복원한다. 임시 디렉터리에서 재검증을 통과해야 최종 이름으로 옮긴다. 운영 폴더는 자동 교체하지 않는다.
- 실측 백업의 임시 사본에서 파일 누락, 같은 크기의 변조, DB 손상, 목록 불일치를 각각 재현했다. 네 경우 모두 복원 경로가 생성되지 않았다. 복원 후 v2 파일을 삭제하거나 변조하면 활성화가 거부되고 v3가 유지됐다. [회귀 테스트](../../tests/unit/test_mm_backup.py)는 WAL, 복사 중단, 심볼릭 링크와 기존 경로 보호도 다룬다.
- 실패하면 기존 레지스트리를 유지하고 정상 사본을 다른 빈 경로에 복원해 검증한다. 체크섬은 출처를 인증하지 않으므로 신뢰하는 로컬 사본만 사용한다. 같은 내장 디스크의 백업은 디스크 고장에 대비할 수 없다.

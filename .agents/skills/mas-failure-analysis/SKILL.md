---
name: mas-failure-analysis
description: 협력 실패 리플레이, 정책 예외 또는 SQLite 요청 복구의 원인을 조사할 때 사용한다.
---

1. 재현할 최소 시드·설정과 최초로 결과가 갈라진 틱 또는 저장 단계를 찾는다. 원본 기록은 보존한다.
2. 협력은 발신→전달→배정→공동 운반→배송을 나누고 반복 위치와 에너지를 대조한다. 저장 실패는 요청→응답→확정과 실제 호출 횟수를 대조한다.
3. SQLite는 임시 DB에서 .venv/bin/python -B -m pytest -q tests/unit/test_mm_session.py tests/unit/test_mm_crash.py 로 검증한다. 실제 모델 호출은 피한다.
4. 증상·확인한 원인·미검증 가설·최소 회귀 검사를 구분해 보고한다.

---
name: mas-reproduce-result
description: 공개된 CO-07 협력 결과와 CO-08 학습 제외 자료의 재현·검증에 사용한다.
---

저장소 루트에서 아래 두 명령을 차례로 실행한다.

    .venv/bin/python -B scripts/cooperation_report.py --check
    .venv/bin/python -B scripts/cooperation_handoff.py --check

공개 결과를 다시 쓰지 않도록 --check를 유지한다. 첫 명령의 효과·구간·승무패와 두 번째 명령의 제외 지형·에피소드 수를 기록한다. 불일치 시 소스와 입력 지문부터 비교한다. CSV 재집계와 시뮬레이션 재실행을 구분하고 학습이나 배포를 개시하지 않는다.

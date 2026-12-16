"""실행 기록(F08). Runner 리스너로 `runs/<run_id>/`에 manifest·초기 상태·Tick 이벤트·요약을 쓴다.

`core`·`policies`·`runner`는 이 패키지를 모른다. 기록기를 Runner에 붙이는 것은 CLI(와 F09 실험)의
일이다.
"""

from mas_sandbox.telemetry.recorder import RunRecorder, make_run_id
from mas_sandbox.telemetry.schema import SCHEMA_VERSION

__all__ = ["SCHEMA_VERSION", "RunRecorder", "make_run_id"]

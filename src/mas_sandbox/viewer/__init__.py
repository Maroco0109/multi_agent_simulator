"""관찰 Viewer(F11, DD-28).

`controller`는 Pygame을 import하지 않는다. 화면은 `pygame_viewer`가 그리며, Pygame은 `viewer`
optional 의존성이다(`uv sync --extra viewer`). 이 패키지를 import해도 Pygame은 불러오지 않는다.
"""

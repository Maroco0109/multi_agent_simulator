import runpy

module = runpy.run_path("scripts/compare.py")
Controls = module["Controls"]


def test_steps_clamp_and_pause_and_restart():
    c = Controls(2)
    c.command("space")
    c.update(0.2)
    assert (c.tick, c.playing) == (2, False)
    c.command("right")
    assert c.tick == 2
    c.command("left")
    assert c.tick == 1
    c.command("r")
    c.command("left")
    assert c.tick == 0
    assert c.command("escape") is False


def test_failure_navigation_skips_current_and_keeps_last():
    c = Controls(200, (34, 80))
    c.command("space")
    c.command("f")
    assert (c.tick, c.playing) == (34, False)
    c.command("f")
    c.command("f")
    assert c.tick == 80


def test_speed_bounds_fractional_time_and_display_toggles():
    c = Controls(100)
    for _ in range(10):
        c.command("-")
    assert c.speed == 1
    c.command("space")
    c.update(0.4)
    c.update(0.7)
    assert c.tick == 1
    for _ in range(10):
        c.command("+")
    assert c.speed == 120
    c.command("p")
    c.command("v")
    c.command("3")
    assert (c.paths, c.vision, c.selected) == (False, False, 2)


def test_letterbox_preserves_aspect():
    fit = module["fitted_size"]
    assert fit(1280, 900) == (1280, 720)
    assert fit(640, 360) == (640, 360)
    assert fit(1000, 720) == (1000, 562)

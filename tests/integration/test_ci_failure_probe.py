def test_ci_failure_probe():
    assert 1 == 2, "CI-02 intentional failure on diagnostic branch only"

import pytest


@pytest.fixture
def report(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import ci_report

    def check(extra="", *, local=False, passed=True):
        path = tmp_path / "result.xml"
        success = '<testcase name="ok"/>' if passed else ""
        path.write_text(f"<testsuites><testsuite>{success}{extra}</testsuite></testsuites>")
        ci_report.check_report(path, has_artifacts=local)

    return check


AUDIT = (
    '<testcase classname="tests.unit.test_si_audit" '
    'name="test_replay_detects_changed_version_and_missing_record">'
    '<skipped message="Local ADV-07 artifacts unavailable"/></testcase>'
)


def test_allowed_results(report):
    report(local=True)
    report()
    report(AUDIT)


@pytest.mark.parametrize(
    "extra",
    [
        AUDIT.replace("test_si_audit", "test_other"),
        AUDIT.replace("missing_record", "other"),
        AUDIT.replace("unavailable", "corrupt"),
        AUDIT * 2,
        "<testcase><failure/></testcase>",
        "<testcase><error/></testcase>",
    ],
)
def test_unexpected_results(report, extra):
    with pytest.raises(ValueError):
        report(extra)


def test_requires_success_and_only_allows_missing_local_input(report):
    with pytest.raises(ValueError):
        report(passed=False)
    with pytest.raises(ValueError):
        report(AUDIT, passed=False)
    with pytest.raises(ValueError):
        report(AUDIT, local=True)

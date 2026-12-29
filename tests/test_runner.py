import sys
import xml.etree.ElementTree as ET

import pytest

from test_time_bombs.runner import WHOLE_COMMAND, RunError, Runner, Test, detect, read_json, read_junit


@pytest.mark.parametrize(
    "command, kind",
    [
        (["pytest", "-q"], "pytest"),
        (["python", "-m", "pytest"], "pytest"),
        (["uv", "run", "pytest"], "pytest"),
        (["npx", "vitest"], "vitest"),
        (["./node_modules/.bin/jest"], "jest"),
        (["go", "test", "./..."], "other"),
    ],
)
def test_knows_the_test_runner(command, kind):
    assert detect(command) == kind


def test_reads_junit():
    run = read_junit(
        ET.fromstring(
            """<testsuites><testsuite>
            <testcase classname="tests.test_a.TestX" name="test_ok[1]" file="tests/test_a.py" line="3"/>
            <testcase classname="tests.test_a" name="test_bad" file="tests/test_a.py" line="9">
              <failure message="assert 1 == 2&#10; more">text</failure></testcase>
            <testcase classname="tests.test_a" name="test_no" file="tests/test_a.py"><skipped/></testcase>
            <testcase classname="Money" name="adds"><error>first&#10;last</error></testcase>
            </testsuite></testsuites>"""
        )
    )
    assert run.passed == {Test("TestX.test_ok[1]", "tests/test_a.py")}
    bad = run.failed[Test("test_bad", "tests/test_a.py")]
    assert (bad.message, bad.line) == ("assert 1 == 2", 9)
    assert run.failed[Test("Money.adds")].message == "last"


def test_reads_the_json_of_jest_and_vitest(tmp_path):
    cases = [
        {"fullName": "cart adds", "status": "passed"},
        {"fullName": "cart expires", "status": "failed", "failureMessages": ["\x1b[31mExpected 1\x1b[0m\nat x"]},
        {"fullName": "cart later", "status": "pending"},
    ]
    broken = {"name": str(tmp_path / "b.test.ts"), "status": "failed", "message": "no such module", "assertionResults": []}
    data = {"testResults": [{"name": str(tmp_path / "src/a.test.ts"), "status": "failed", "assertionResults": cases}, broken]}
    run = read_json(data, str(tmp_path))
    assert run.passed == {Test("cart adds", "src/a.test.ts")}
    assert {str(test): failure.message for test, failure in run.failed.items()} == {
        "src/a.test.ts > cart expires": "Expected 1",
        "b.test.ts > (the file does not load)": "no such module",
    }


def test_other_commands_count_as_one_test(tmp_path):
    good = Runner([sys.executable, "-c", "pass"], "", tmp_path).run()
    bad = Runner([sys.executable, "-c", "raise SystemExit('certificate expired')"], "", tmp_path).run()
    assert good.passed == {Test(WHOLE_COMMAND)} and not good.failed
    assert bad.failed[Test(WHOLE_COMMAND)].message == "certificate expired"


def test_reads_a_junit_file_that_the_command_writes(tmp_path):
    script = "open('out.xml', 'w').write('<testsuite><testcase name=\"a\"/></testsuite>')"
    runner = Runner([sys.executable, "-c", script], "", tmp_path, junit="out.xml")
    assert runner.run().passed == {Test("a")}


def test_an_old_report_is_not_read_again(tmp_path):
    (tmp_path / "out.xml").write_text('<testsuite><testcase name="old"/></testsuite>')
    run = Runner([sys.executable, "-c", "raise SystemExit(3)"], "", tmp_path, junit="out.xml").run()
    assert not run.passed and Test(WHOLE_COMMAND) in run.failed


def test_a_slow_run_is_stopped(tmp_path):
    run = Runner([sys.executable, "-c", "import time; time.sleep(30)"], "", tmp_path, timeout=1).run()
    assert "1 seconds" in run.failed[Test(WHOLE_COMMAND)].message


def test_a_missing_program_is_an_error(tmp_path):
    with pytest.raises(RunError, match="cannot start nothing-here"):
        Runner(["nothing-here"], "", tmp_path).run()

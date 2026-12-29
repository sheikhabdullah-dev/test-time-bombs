"""These tests move the real clock of real test runs, so they need a C compiler."""

import json
import sys
from datetime import date, datetime, timedelta, timezone

import pytest

from test_time_bombs.cli import main
from test_time_bombs.scan import days_to_check

PYTEST = [sys.executable, "-m", "pytest", "-q"]


def today():
    return datetime.now(timezone.utc).date()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "conftest.py").write_text("")

    def write(name, text):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run(*options, command=PYTEST, code=1):
        assert main([*options, "--json", "out.json", "--", *command]) == code
        return json.loads((tmp_path / "out.json").read_text())

    run.write = write
    return run


def test_finds_the_first_day_and_the_date(project):
    last = today() + timedelta(days=40)
    project.write(
        "tests/test_a.py",
        "from datetime import date, datetime, timezone\n"
        "NOW = datetime.now(timezone.utc).date()\n\n\n"
        "def test_coupon():\n"
        "    created = '2025-05-05'\n"
        f"    assert created and str(NOW) <= '{last}'\n\n\n"
        "def test_fine():\n"
        "    assert NOW > date(2025, 1, 1)\n",
    )
    [bomb] = project("--within", "90d")["time_bombs"]
    assert bomb["name"] == "test_coupon"
    assert bomb["fails_from"] == str(last + timedelta(days=1))
    assert bomb["causes"] == [{"file": "tests/test_a.py", "line": 7, "date": str(last)}]
    assert bomb["passes_again_by"] is None


def test_every_test_gets_its_own_first_day(project):
    ends = [datetime.now(timezone.utc) + timedelta(days=33 + n, hours=5 * n) for n in range(10)]
    lines = ["from datetime import datetime, timezone", ""]
    for number, end in enumerate(ends):
        lines += [
            f"def test_{number}():",
            f"    assert datetime.now(timezone.utc) < datetime.fromisoformat('{end:%Y-%m-%dT%H:%M:%S}+00:00')",
            "",
        ]
    project.write("test_a.py", "\n".join(lines))
    bombs = project("--within", "50d", "--no-cause", "--only-dates")["time_bombs"]
    assert {bomb["name"]: bomb["fails_from"] for bomb in bombs} == {
        f"test_{number}": f"{end:%Y-%m-%d}" for number, end in enumerate(ends)
    }


def test_finds_the_date_in_a_data_file(project):
    last = today() + timedelta(days=10)
    project.write("tests/data/coupon.json", json.dumps({"code": "A", "ends": str(last)}))
    project.write(
        "tests/test_a.py",
        "import json, pathlib\nfrom datetime import datetime, timezone\n\n"
        "def test_coupon():\n"
        "    data = json.loads((pathlib.Path(__file__).parent / 'data/coupon.json').read_text())\n"
        "    assert str(datetime.now(timezone.utc).date()) <= data['ends']\n",
    )
    [bomb] = project("--within", "30d")["time_bombs"]
    assert bomb["causes"] == [{"file": "tests/data/coupon.json", "line": 1, "date": str(last)}]


def test_runs_in_a_folder_below_the_project_root(project, tmp_path, monkeypatch):
    last = today() + timedelta(days=10)
    project.write("pyproject.toml", '[tool.pytest.ini_options]\ntestpaths = ["app"]\n')
    project.write(
        "app/test_a.py",
        "from datetime import datetime, timezone\n\n"
        f"def test_a():\n    assert str(datetime.now(timezone.utc).date()) <= '{last}'\n",
    )
    monkeypatch.chdir(tmp_path / "app")
    assert main(["--within", "30d", "--json", str(tmp_path / "out.json"), "--", *PYTEST]) == 1
    [bomb] = json.loads((tmp_path / "out.json").read_text())["time_bombs"]
    assert bomb["file"] == "test_a.py"
    assert [cause["date"] for cause in bomb["causes"]] == [str(last)]


def test_a_file_that_cannot_run_alone_is_an_error(project, capsys):
    project.write(
        "test_a.py",
        "import sys\nfrom datetime import datetime, timezone\n\n"
        "if any(word.endswith('test_a.py') for word in sys.argv):\n    sys.exit('run them all')\n\n"
        f"def test_a():\n    assert str(datetime.now(timezone.utc).date()) <= '{today()}'\n",
    )
    assert main(["--within", "2d", "--", *PYTEST]) == 2
    assert "cannot run a test file on its own" in capsys.readouterr().err


def test_finds_two_dates_that_have_to_move_together(project):
    last = today() + timedelta(days=10)
    project.write(
        "test_a.py",
        "from datetime import datetime, timezone\n\n"
        "def test_range():\n"
        f"    ends, copy = '{last}', '{last}'\n"
        "    assert ends == copy and str(datetime.now(timezone.utc).date()) <= ends\n",
    )
    [bomb] = project("--within", "30d")["time_bombs"]
    assert [cause["date"] for cause in bomb["causes"]] == [str(last)] * 2


def test_finds_a_year(project):
    year = today().year
    project.write(
        "test_a.py",
        "from datetime import datetime, timezone\n\n"
        "def test_season():\n"
        f"    assert datetime.now(timezone.utc).year == {year}\n",
    )
    [bomb] = project("--within", "1y")["time_bombs"]
    assert bomb["fails_from"] == f"{year + 1}-01-01"
    assert [cause["date"] for cause in bomb["causes"]] == [str(year)]


def test_a_day_that_passes_again(project):
    day = today() + timedelta(days=7)
    project.write(
        "test_a.py",
        "from datetime import datetime, timezone\n\n"
        "def test_a():\n"
        "    created = '2025-05-05'\n"
        f"    assert created and datetime.now(timezone.utc).strftime('%m%d') != '{day:%m%d}'\n",
    )
    [bomb] = project("--at", str(day), "--at", str(day + timedelta(days=9)))["time_bombs"]
    assert bomb["fails_from"] == str(day)
    assert bomb["passes_again_by"] == str(day + timedelta(days=1))
    assert bomb["causes"] == []


def test_a_time_zone_failure(project):
    project.write(
        "test_a.py",
        "import time\n\ndef test_zone():\n    assert -10 * 3600 <= time.timezone <= 10 * 3600\n",
    )
    result = project("--within", "1d", code=0)
    assert [item["clock"] for item in result["other_clocks"]] == [
        "UTC+14 (Pacific/Kiritimati)",
        "UTC-11 (Pacific/Pago_Pago)",
    ]


def test_a_failure_just_after_midnight(project):
    if datetime.now(timezone.utc).hour == 0:
        pytest.skip("this test needs any other hour")
    project.write(
        "test_a.py",
        "from datetime import datetime, timezone\n\ndef test_a():\n    assert datetime.now(timezone.utc).hour != 0\n",
    )
    result = project("--within", "1d", code=0)
    assert [item["clock"] for item in result["other_clocks"]] == ["00:01 UTC"]


def test_a_test_that_fails_today_is_left_out(project):
    project.write("test_a.py", "def test_bad():\n    assert 0\n\ndef test_good():\n    pass\n")
    result = project("--within", "1d", code=0)
    assert result["tests_passing_today"] == 1
    assert [test["name"] for test in result["tests_failing_today"]] == ["test_bad"]
    assert result["time_bombs"] == result["flaky"] == []


def test_a_file_that_stops_loading(project):
    last = today() + timedelta(days=3)
    project.write(
        "test_a.py",
        "from datetime import datetime, timezone\n"
        f"if str(datetime.now(timezone.utc).date()) > '{last}':\n    raise RuntimeError('licence ended')\n\n"
        "def test_a():\n    pass\n",
    )
    [bomb] = project("--within", "30d")["time_bombs"]
    assert bomb["fails_from"] == str(last + timedelta(days=1))
    assert [cause["date"] for cause in bomb["causes"]] == [str(last)]


def test_any_other_command(project):
    last = today() + timedelta(days=5)
    script = f"import datetime as d; assert str(d.datetime.now(d.timezone.utc).date()) <= '{last}', 'too late'"
    [bomb] = project("--within", "30d", command=[sys.executable, "-c", script])["time_bombs"]
    assert bomb["fails_from"] == str(last + timedelta(days=1))
    assert "too late" in bomb["message"]


def test_fail_within(project):
    last = today() + timedelta(days=20)
    project.write(
        "test_a.py",
        f"from datetime import datetime, timezone\n\ndef test_a():\n    assert str(datetime.now(timezone.utc).date()) <= '{last}'\n",
    )
    project("--within", "30d", "--fail-within", "10d", "--no-cause", "--only-dates", code=0)
    project("--within", "30d", "--fail-within", "30d", "--no-cause", "--only-dates", code=1)


def test_the_project_is_not_changed(project, tmp_path):
    last = today() + timedelta(days=2)
    text = f"from datetime import date\n\ndef test_a():\n    assert str(date.today()) <= '{last}'\n"
    project.write("test_a.py", text)
    project("--within", "7d")
    assert (tmp_path / "test_a.py").read_text() == text


def test_errors(project, capsys):
    project.write("test_a.py", "def test_a():\n    assert 0\n")
    assert main(["--within", "1d", "--", *PYTEST]) == 2
    assert "no test passes today" in capsys.readouterr().err
    assert main(["--at", "2020-01-01", "--", *PYTEST]) == 2
    assert "after today" in capsys.readouterr().err
    for wrong in ([], ["--within", "2x", "--", "pytest"], ["--at", "soon", "--", "pytest"]):
        with pytest.raises(SystemExit) as stop:
            main(wrong)
        assert stop.value.code == 2


def test_missing_compiler(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.delenv("CC", raising=False)
    monkeypatch.setenv("PATH", "")
    assert main(["--", "true"]) == 2
    assert "a C compiler is needed" in capsys.readouterr().err


def test_go_is_refused(capsys):
    assert main(["--", "go", "test", "./..."]) == 2
    assert "Go programs" in capsys.readouterr().err


def test_dates_to_check():
    start = date(2026, 12, 29)
    days = [start + timedelta(days=offset) for offset in days_to_check(start, 730)]
    for day in (date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1), date(2028, 2, 29), date(2028, 12, 28)):
        assert day in days
    assert days_to_check(start, 3) == [1, 2, 3]
    assert max(days_to_check(start, 3650)) == 3650

import xml.etree.ElementTree as ET
from datetime import date, timedelta

from test_time_bombs.literals import Literal
from test_time_bombs.report import as_markdown, as_svg, as_text
from test_time_bombs.runner import Failure, Test
from test_time_bombs.scan import Bomb, Report

TODAY = date(2026, 12, 30)


def report(bombs):
    end = TODAY + timedelta(days=730)
    return Report(TODAY, end, [date(2027, 1, 1), end], 12, {}, bombs, [], [])


def bomb(name="test_a", days=93, again=None, causes=()):
    day = TODAY + timedelta(days=days)
    return Bomb(Test(name, "tests/test_a.py"), Failure("assert <x> | y", 3), days, day, again, list(causes))


def test_text():
    cause = Literal("tests/test_a.py", 0, 10, 7, "2027-04-01", "")
    text = as_text(report([bomb(causes=[cause])]))
    assert "from 2 Apr 2027  (in 93 days)" in text
    assert "cause: tests/test_a.py:7: 2027-04-01" in text
    assert text.endswith("1 test will start to fail, the first on 2 Apr 2027 (12 tests checked, 2 dates)")
    assert as_text(report([])).startswith("no test starts to fail before 29 Dec 2028")


def test_text_for_one_day():
    assert "on 2 Apr 2027, passes again the next day" in as_text(report([bomb(again=date(2027, 4, 3))]))
    assert "passes again by 29 Dec 2027" in as_text(report([bomb(again=date(2027, 12, 29))]))


def test_markdown_keeps_the_table_whole():
    row = [line for line in as_markdown(report([bomb(name="a|b `c` <d>")])).splitlines() if "a\\|b" in line]
    assert row == ["| from 2 Apr 2027 | `tests/test_a.py > a\\|b 'c' <d>` | assert &lt;x&gt; \\| y |"]


def test_picture_is_valid_and_red_starts_on_the_right_day():
    root = ET.fromstring(as_svg(report([bomb(name="a & <b>", days=365)])))
    assert "1 test will start to fail, the first on 30 Dec 2027" in "".join(root.itertext())
    red = [item for item in root.iter() if item.get("fill") == "#ef4444"]
    assert len(red) == 1 and float(red[0].get("x")) == 24 + 912 / 2
    assert "more not shown" in as_svg(report([bomb(name=f"t{n}") for n in range(25)]))

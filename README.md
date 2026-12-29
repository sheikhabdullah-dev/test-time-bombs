# Test Time Bombs

Find tests that pass today and will fail on a future date, and the date in the code that causes it.

![Four tests on a timeline of two years. Each is green until the day it starts to fail, then red](docs/timeline.svg)

A test says a coupon ends on 31 March 2027. It passes for months. On 1 April the build is red for everyone, and nobody changed anything. Hard-coded dates, expired certificates and tokens, New Year, 29 February and midnight all do this.

`test-time-bombs` runs your tests with the clock moved ahead, finds the first day each one fails, and then **proves** which date is to blame.

```console
$ test-time-bombs -- pytest
from 1 Jan 2027  (in 3 days)
  tests/test_shop.py > test_orders_this_year
  AssertionError: assert 0 == 1
  cause: tests/test_shop.py:22: 2026

from 1 Apr 2027  (in 93 days)
  tests/test_shop.py > test_coupon_is_active
  AssertionError: assert False
  cause: tests/test_shop.py:7: date(2027, 3, 31)

from 30 Jun 2027  (in 183 days)
  tests/test_shop.py > test_token_is_valid
  AssertionError: assert ('2026-11-02' and False)
  cause: tests/test_shop.py:13: 2027-06-30

on 29 Feb 2028, passes again the next day  (in 427 days)
  tests/test_shop.py > test_anniversary
  ValueError: day is out of range for month
  note: no date in the test files explains it: look at the code under test, or at certificates and data files

4 tests will start to fail, the first on 1 Jan 2027 (5 tests checked, 10 dates)
```

## Install

Linux, Python 3.10 or newer, and a C compiler. There are no other dependencies.

```bash
pipx install git+https://github.com/sheikhabdullah-dev/test-time-bombs
```

## Use

Put your normal test command after `--`:

```bash
test-time-bombs -- pytest
test-time-bombs -- npx vitest
test-time-bombs -- npx jest
test-time-bombs --junit report.xml -- <a command that writes a JUnit report>
test-time-bombs -- ./run-tests.sh        # any command, counted as one test
```

| Option | What it does |
| --- | --- |
| `--within 90d` | How far to look: `90d`, `26w`, `6m`, `2y`. The default is two years |
| `--at 2027-01-01` | Check only this date. Can be repeated |
| `--fail-within 60d` | Exit with 1 only for tests that fail this soon |
| `--only-dates` | Skip the runs in other time zones and just after midnight |
| `--no-cause` | Do not look for the date that causes a failure |
| `--timeout 600` | Stop one run of the tests after this many seconds |
| `--json`, `--markdown`, `--svg` | Also write the result to a file. `--svg` draws the picture above |

It exits with 0 if there is nothing to fix, 1 if a test will fail, and 2 if it could not run.

## GitHub Action

```yaml
name: Time bombs
on:
  schedule:
    - cron: "17 4 * * 1"
  workflow_dispatch:
permissions:
  contents: read
jobs:
  scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with:
          python-version: "3.13"
      - run: pip install -r requirements.txt   # whatever your tests need
      - uses: sheikhabdullah-dev/test-time-bombs@main
        with:
          command: pytest
          fail-within: 60d
```

The result is a table in the job summary.

## How it works

1. **Today.** The tests run once. Those that already fail are left out.
2. **Later dates.** They run again tomorrow, in a week, on the 31st, on 1 January, on 29 February, and so on up to two years. They also run in UTC+14, in UTC-11 and one minute after midnight UTC.
3. **The first day.** Halving the days in between finds the day a test starts to fail. Each failure is run once more on both dates, so a flaky test is not reported as a time bomb.
4. **The cause.** In a copy of the project, every date in the test file moves ahead by as many days as the clock. If the test passes again, dates are put back until only the ones that matter are left. If the test file does not explain it, the files next to it are tried too.

The clock is moved by [a small C file](src/test_time_bombs/clock.c), compiled on first use and loaded with `LD_PRELOAD`. Only the wall clock moves: sleeps, timeouts and monotonic clocks keep real time, and a file written during the run still looks new.

## How well it works

`clock.c` is tested with Python, Node.js, Ruby, PHP, Perl and Bash. On two generated suites with 40 tests each, with deadlines in six formats and two other dates in every test, it found the right first day and the right line for all 80.

## Limits

- **Linux on x86-64 or arm64 only.** On macOS or Windows, use a container or the GitHub Action. arm64 is not tested yet.
- **Go is not supported**, because Go programs read the clock directly. Use [`epochd scan`](https://github.com/bkaznowski/epochd), which is made for Go.
- Programs that another program starts with an empty environment, and services such as a database, keep the real date.
- Tests that call real HTTPS sites can fail at a later date because the certificate of the site looks expired.
- It runs the whole suite 14 times, then the files with a time bomb about 15 more times for each one. Run it weekly, not on every push.
- A test that fails only on a day that is not checked is missed. Add the day with `--at`.
- It finds dates such as `2027-03-31`, `date(2027, 3, 31)`, `31 Mar 2027`, `20270331`, Unix times and bare years. Other forms are found as time bombs, but without the cause.

## Similar tools

- [epochd](https://github.com/bkaznowski/epochd) moves the clock of running programs, containers and pods. Its `scan` finds the first failing day, for each test with Go and for the whole command in other languages.
- [clockprobe](https://github.com/noesis-bot/clockprobe) runs a suite under shifted clocks with libfaketime and finds the time a test flips.
- [freezegun](https://github.com/spulec/freezegun), [time-machine](https://github.com/adamchainz/time-machine) and `vi.setSystemTime` set the time inside a test. They are a good way to fix what this tool finds.

## Develop

```bash
pip install -e . pytest ruff
pytest
ruff check .
```

MIT licence.

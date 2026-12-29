"""Run a test command at some date and read the result of every test."""

import json
import os
import re
import shlex
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from .clock import moved_environment

WHOLE_COMMAND = "(the whole command)"


class RunError(Exception):
    """The test command cannot be used."""


@dataclass(frozen=True)
class Test:
    __test__ = False  # not a test class for pytest

    name: str
    file: str = ""

    def __str__(self):
        return f"{self.file} > {self.name}" if self.file else self.name


@dataclass
class Failure:
    message: str
    line: int = 0


@dataclass
class Run:
    passed: set = field(default_factory=set)
    failed: dict = field(default_factory=dict)


def detect(command):
    """Return the kind of test runner a command starts: pytest, vitest, jest or other."""
    for word in command:
        name = os.path.basename(word)
        if name in ("pytest", "py.test"):
            return "pytest"
        if name in ("vitest", "jest"):
            return name
    return "other"


class Runner:
    def __init__(self, command, library, folder=".", junit=None, timeout=None):
        self.command = list(command)
        self.library = library
        self.folder = os.path.abspath(folder)
        self.junit = junit
        self.timeout = timeout
        self.kind = "junit" if junit else detect(command)
        if os.path.basename(self.command[0]) == "go":
            raise RunError("Go programs read the clock without the system library, so it cannot be moved; try epochd scan")
        self.runs = 0

    def in_folder(self, folder):
        """Return the same runner for a copy of the project."""
        return Runner(self.command, self.library, folder, self.junit, self.timeout)

    def run(self, seconds=0, zone=None, files=()):
        """Run the tests with the clock `seconds` ahead. `files` limits the run to those test files."""
        self.runs += 1
        with tempfile.TemporaryDirectory() as temp:
            report = os.path.join(self.folder, self.junit) if self.junit else os.path.join(temp, "report")
            if self.junit and os.path.exists(report):
                os.remove(report)
            command = self.command + self._report_options(report) + self._files(files)
            env = moved_environment(self.library, seconds, zone)
            try:
                done = subprocess.run(
                    command, check=False, cwd=self.folder, env=env, timeout=self.timeout, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                )
            except FileNotFoundError as error:
                raise RunError(f"cannot start {command[0]}: {error.strerror}") from None
            except subprocess.TimeoutExpired:
                return Run(failed={Test(WHOLE_COMMAND): Failure(f"no result after {self.timeout} seconds")})
            result = self._read(report)
        if done.returncode and not result.failed:
            result.failed[Test(WHOLE_COMMAND)] = Failure(_last_line(done.stdout))
        elif not done.returncode and not result.passed and not result.failed:
            result.passed.add(Test(WHOLE_COMMAND))
        return result

    def _report_options(self, report):
        if self.kind == "pytest":
            # With the root set here, the report names files relative to this folder.
            return [f"--rootdir={self.folder}", "-p", "no:cacheprovider", "-o", "junit_family=xunit1", f"--junitxml={report}"]
        if self.kind == "vitest":
            run = [] if "run" in self.command or "--run" in self.command else ["--run"]
            return run + ["--reporter=json", f"--outputFile={report}"]
        if self.kind == "jest":
            return ["--json", f"--outputFile={report}"]
        return []

    def _files(self, files):
        return sorted(files) if self.kind in ("pytest", "vitest", "jest") else []

    def _read(self, report):
        if not os.path.exists(report):
            return Run()
        try:
            if self.kind in ("vitest", "jest"):
                with open(report, encoding="utf-8") as source:
                    return read_json(json.load(source), self.folder)
            return read_junit(ET.parse(report).getroot())
        except (ValueError, ET.ParseError) as error:
            raise RunError(f"cannot read the test report: {error}") from None


def read_junit(root):
    """Read a JUnit XML report."""
    run = Run()
    for case in root.iter("testcase"):
        file = case.get("file") or ""
        group = case.get("classname") or ""
        if file.endswith(".py"):
            # pytest repeats the file as the first part of the class name.
            module = file[:-3].replace("/", ".")
            group = group[len(module):].lstrip(".") if group.startswith(module) else group
        test = Test(".".join(filter(None, [group, case.get("name")])), file)
        problem = case.find("failure") if case.find("failure") is not None else case.find("error")
        if problem is not None:
            message = problem.get("message") or _last_line(problem.text or "")
            run.failed[test] = Failure(_first_line(message), int(case.get("line") or 0))
        elif case.find("skipped") is None:
            run.passed.add(test)
    run.passed -= set(run.failed)
    return run


def read_json(data, folder):
    """Read the JSON report that Jest and Vitest share."""
    run = Run()
    for suite in data.get("testResults", []):
        file = os.path.relpath(suite["name"], os.path.realpath(folder))
        cases = suite.get("assertionResults", [])
        for case in cases:
            test = Test(case["fullName"], file)
            if case["status"] == "failed":
                line = (case.get("location") or {}).get("line") or 0
                run.failed[test] = Failure(_first_line("\n".join(case.get("failureMessages") or [])), line)
            elif case["status"] == "passed":
                run.passed.add(test)
        if suite.get("status") == "failed" and not any(case["status"] == "failed" for case in cases):
            run.failed[Test("(the file does not load)", file)] = Failure(_first_line(suite.get("message") or ""))
    run.passed -= set(run.failed)
    return run


def _clean(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def _first_line(text):
    lines = [line.strip() for line in _clean(text).splitlines() if line.strip()]
    return lines[0][:200] if lines else ""


def _last_line(text):
    lines = [line.strip() for line in _clean(text).splitlines() if line.strip()]
    return lines[-1][:200] if lines else ""


def show(command):
    return shlex.join(command)

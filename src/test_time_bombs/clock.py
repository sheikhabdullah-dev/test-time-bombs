"""Start a program with its wall clock moved."""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DAY = 86400
SOURCE = Path(__file__).with_name("clock.c")


class ClockError(Exception):
    """The clock of a program cannot be moved on this machine."""


def build(cache=None):
    """Compile clock.c once and return the path of the library."""
    if not sys.platform.startswith("linux") or platform.machine() not in ("x86_64", "aarch64"):
        raise ClockError("this tool needs Linux on x86-64 or arm64; on another system, run it in a container or in CI")
    folder = Path(cache or os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "test-time-bombs"
    version = hashlib.sha256(SOURCE.read_bytes() + repr(platform.libc_ver()).encode()).hexdigest()[:16]
    library = folder / f"clock-{version}-{platform.machine()}.so"
    if library.exists():
        return str(library)
    compiler = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    if not compiler:
        raise ClockError("a C compiler is needed once: use 'apt install gcc libc6-dev' or 'apk add gcc musl-dev'")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        made = os.path.join(temp, "clock.so")
        command = [compiler, "-shared", "-fPIC", "-O2", "-o", made, str(SOURCE), "-ldl"]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode:
            raise ClockError(f"cannot compile the clock library:\n{result.stderr.strip()}")
        os.replace(made, library)
    return str(library)


def moved_environment(library, seconds, zone=None):
    """Return an environment in which programs see a clock that is `seconds` ahead."""
    env = dict(os.environ)
    if zone:
        env["TZ"] = zone
    # The library is loaded for today's run too, so a program that cannot take it fails there and is left out.
    env["LD_PRELOAD"] = " ".join(filter(None, [library, env.get("LD_PRELOAD")]))
    env["TTB_OFFSET"] = str(seconds)
    env["TTB_START"] = str(int(time.time()))
    return env

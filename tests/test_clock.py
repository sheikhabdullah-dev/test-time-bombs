import json
import os
import shutil
import subprocess
import sys
import time

import pytest

from test_time_bombs.clock import DAY, build, moved_environment

AHEAD = 400 * DAY

PROGRAM = """
import json, os, queue, tempfile, threading, time

def took(work):
    start = time.monotonic()
    work()
    return time.monotonic() - start

def wait():
    try:
        queue.Queue().get(timeout=0.2)
    except queue.Empty:
        pass

new = tempfile.NamedTemporaryFile()
print(json.dumps({
    "now": time.time(),
    "sleep": took(lambda: time.sleep(0.2)),
    "event": took(lambda: threading.Event().wait(0.2)),
    "queue": took(wait),
    "new_file": time.time() - os.stat(new.name).st_mtime,
    "old_file": os.stat(__import__("sys").argv[1]).st_mtime,
}))
"""


def run(command, seconds):
    env = moved_environment(build(), seconds)
    return subprocess.run(command, env=env, capture_output=True, text=True, check=True, timeout=60).stdout


@pytest.mark.parametrize("seconds", [0, AHEAD, -AHEAD])
def test_only_the_wall_clock_moves(tmp_path, seconds):
    old = tmp_path / "old"
    old.write_text("")
    os.utime(old, (1_700_000_000, 1_700_000_000))
    seen = json.loads(run([sys.executable, "-c", PROGRAM, str(old)], seconds))
    assert abs(seen["now"] - time.time() - seconds) < 5
    for wait in ("sleep", "event", "queue"):
        assert 0.19 < seen[wait] < 2, wait
    assert abs(seen["new_file"]) < 5
    assert seen["old_file"] == 1_700_000_000


@pytest.mark.parametrize(
    "command",
    [
        ["date", "+%s"],
        ["bash", "-c", "printf '%(%s)T' -1"],
        ["node", "-p", "Math.floor(Date.now() / 1000)"],
        ["perl", "-e", "print time"],
        ["ruby", "-e", "print Time.now.to_i"],
        ["php", "-r", "echo time();"],
    ],
    ids=lambda command: command[0],
)
def test_other_programs(command):
    if not shutil.which(command[0]):
        pytest.skip(f"{command[0]} is not installed")
    assert abs(int(run(command, AHEAD)) - time.time() - AHEAD) < 5


def test_a_new_file_is_new_for_node(tmp_path):
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    script = "const fs=require('fs');fs.writeFileSync(process.argv[1],'');console.log(Date.now()-fs.statSync(process.argv[1]).mtimeMs)"
    assert abs(float(run(["node", "-e", script, str(tmp_path / "new")], AHEAD))) < 5000


DEADLINES = """
#include <pthread.h>
#include <semaphore.h>
#include <stdio.h>
#include <time.h>

static struct timespec soon(void) {
    struct timespec when;
    clock_gettime(CLOCK_REALTIME, &when);
    when.tv_nsec += 200000000;
    if (when.tv_nsec >= 1000000000) { when.tv_sec++; when.tv_nsec -= 1000000000; }
    return when;
}

static void took(struct timespec start) {
    struct timespec end;
    clock_gettime(CLOCK_MONOTONIC, &end);
    printf("%f\\n", end.tv_sec - start.tv_sec + (end.tv_nsec - start.tv_nsec) / 1e9);
}

#define MEASURE(work) { struct timespec start, when = soon(); clock_gettime(CLOCK_MONOTONIC, &start); work; took(start); }

int main(void) {
    sem_t sem;
    pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER, held = PTHREAD_MUTEX_INITIALIZER;
    pthread_cond_t cond = PTHREAD_COND_INITIALIZER;
    sem_init(&sem, 0, 0);
    pthread_mutex_lock(&mutex);
    pthread_mutex_lock(&held);
    MEASURE(sem_timedwait(&sem, &when))
    MEASURE(pthread_cond_timedwait(&cond, &mutex, &when))
    MEASURE(pthread_mutex_timedlock(&held, &when))
    MEASURE(clock_nanosleep(CLOCK_REALTIME, TIMER_ABSTIME, &when, NULL))
}
"""


@pytest.mark.parametrize("seconds", [0, AHEAD])
def test_waits_until_a_wall_clock_time_keep_their_length(tmp_path, seconds):
    (tmp_path / "wait.c").write_text(DEADLINES)
    program = str(tmp_path / "wait")
    subprocess.run([os.environ.get("CC", "cc"), "-pthread", "-o", program, str(tmp_path / "wait.c")], check=True)
    waits = [float(line) for line in run([program], seconds).split()]
    assert len(waits) == 4 and all(0.19 < wait < 1 for wait in waits), waits

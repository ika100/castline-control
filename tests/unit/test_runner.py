"""SubprocessRunner: output, exit codes, deadlines, detach, env, stdin."""

from __future__ import annotations

import sys
import time
from pathlib import Path

from castline_control.runner import SubprocessRunner

PY = sys.executable


def test_captures_output_and_exit_code():
    r = SubprocessRunner().run(
        [PY, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"],
        timeout=10,
    )
    assert r.returncode == 3
    assert r.stdout == "out\n"
    assert r.stderr == "err\n"


def test_stdin_env_and_cwd(tmp_path: Path):
    code = "import os, sys; print(sys.stdin.read() + os.environ['X'] + os.getcwd())"
    r = SubprocessRunner().run(
        [PY, "-c", code], timeout=10, stdin="in-", env={"X": "x-"}, cwd=tmp_path
    )
    assert r.stdout.strip() == "in-x-" + str(tmp_path.resolve())


def test_deadline_kills_the_process():
    start = time.monotonic()
    r = SubprocessRunner().run([PY, "-c", "import time; time.sleep(30)"], timeout=0.3)
    assert r.returncode is None
    assert time.monotonic() - start < 10


def test_detach_leaves_it_running_and_reaps_it(tmp_path: Path):
    marker = tmp_path / "done"
    code = f"import time, pathlib; time.sleep(1); pathlib.Path({str(marker)!r}).write_text('x')"
    r = SubprocessRunner().run([PY, "-c", code], timeout=0.2, detach_on_timeout=True)
    assert r.returncode is None
    assert not marker.exists()
    deadline = time.monotonic() + 15
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.1)
    assert marker.exists()  # not killed at the deadline


def test_missing_program_is_an_error_result():
    r = SubprocessRunner().run(["/nonexistent/program"], timeout=5)
    assert r.returncode == 127
    assert r.stderr.startswith("ERROR:")

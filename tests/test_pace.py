import subprocess
import sys
import time
from itertools import pairwise

import pytest

from strategy_engine.adapters.pace import STALE, Pace, SharedPace

ASK = """
import sys, time
from pathlib import Path
from strategy_engine.adapters.pace import SharedPace
pace = SharedPace("venue", Path(sys.argv[1]))
for _ in range(40):
    now = time.monotonic()
    print(now + pace.turn(0.02))
"""


@pytest.fixture(params=["one process", "shared"])
def pace(request, tmp_path):
    return Pace() if request.param == "one process" else SharedPace("venue", tmp_path)


def test_turns_are_spaced_and_a_refusal_holds_everybody(pace):
    assert pace.turn(1) <= 0
    assert 0.9 < pace.turn(1) <= 1
    pace.back_off(10)
    assert 9.9 < pace.turn(1) <= 10
    pace.back_off(3)  # a shorter wait doesn't cut a longer one short
    assert 10.9 < pace.turn(1) <= 11


def test_processes_share_one_pace(tmp_path):
    """Three programs at once never get two turns closer together than one program would."""
    cmd = [sys.executable, "-c", ASK, str(tmp_path)]
    running = [subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) for _ in range(3)]
    turns = sorted(float(line) for p in running for line in p.communicate(timeout=20)[0].split())
    assert len(turns) == 120
    assert min(b - a for a, b in pairwise(turns)) > 0.0195


def test_a_time_from_before_a_reboot_is_ignored(tmp_path):
    (tmp_path / "venue.pace").write_text(str(time.monotonic() + STALE + 1000))
    assert SharedPace("venue", tmp_path).turn(1) <= 0

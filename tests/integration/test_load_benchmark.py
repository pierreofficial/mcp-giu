"""The load test (T102) at 3 students: the CI check that it runs, stays on this
machine, makes the planned calls and reports numbers only.

The full 20-student run is manual (docs/engineering/testing.md#load-test).
"""

import json
import subprocess
import sys
from pathlib import Path

from benchmark.load_scenario import Sizes, make_plan
from sqlalchemy import Engine

LOAD = Path(__file__).resolve().parents[1] / "benchmark" / "load.py"
# Seed 108 at 3 students reads 3 long PDFs. At 600 pages they pass one read_file chunk
# of about 10,000 tokens (T085), so the readers follow `Next:` footers.
SIZES = Sizes(students=3, spread=5, seed=108, scanned_pages=1, long_pages=600)
# Prefixes of every synthetic title, file word, course code and name, username and
# password in the scenario.
PRIVATE = ("Loaditem", "loadword", "Loadcourse", "LOAD 0", "fake.", "Fake-Load")


def test_three_students_stay_local_follow_the_plan_and_report_numbers_only(
    migrated_engine: Engine, tmp_path: Path
) -> None:
    report_file = tmp_path / "load.json"
    finished = subprocess.run(
        [
            sys.executable,
            str(LOAD),
            *("--students", str(SIZES.students), "--spread", str(SIZES.spread)),
            *("--seed", str(SIZES.seed), "--scanned-pages", str(SIZES.scanned_pages)),
            *("--long-pages", str(SIZES.long_pages), "--json", str(report_file)),
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert finished.returncode == 0, finished.stderr[-3000:]
    report = json.loads(report_file.read_text(encoding="utf-8"))

    assert report["left_the_machine"] == {"driver": 0, "web": 0, "worker": 0}
    assert report["cms"]["allow_list_failures"] == 0
    assert report["cms"]["requests"] > 0
    assert report["errors"] == {}
    assert report["calls"]["cached"]["n"] > 0
    assert report["calls"]["first"]["n"] > 0
    assert report["all_ready"] is not None
    assert all(job["failed"] == 0 for job in report["jobs"].values())
    assert {"extract", "ocr"} <= report["jobs"].keys()

    plan = make_plan(SIZES)
    for student in plan.students:
        executed = report["students"][str(student.number)]
        planned = [
            (call["tool"], call["arguments"])
            for call in executed
            if call["how"] == "planned"
        ]
        assert planned == [(c.tool, dict(c.arguments)) for c in student.calls]
    assert any(
        call["how"] == "next" for calls in report["students"].values() for call in calls
    )

    for output in (finished.stdout, report_file.read_text(encoding="utf-8")):
        assert not [word for word in PRIVATE if word in output]

"""A reader that closes the pipe early (`mizanbench models | head`) is not an
error in the input: the CLI stops quietly, with exit status 1 and nothing on
stderr. Before the fix it printed "mizanbench: error: cannot read bundled
pricing catalog: Broken pipe", or Python's own "Exception ignored ...
BrokenPipeError" at shutdown when the output was still buffered.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mizanbench import PricingCatalog
from mizanbench.cli import main

SRC = Path(__file__).resolve().parent.parent / "src"

# examples/workload.yaml is not shipped in the sdist, so the tests write their
# own workload, naming whichever model the bundled catalogue lists first.
WORKLOAD = """\
workload: {{ requests_per_day: 1000, avg_input_tokens: 500, avg_output_tokens: 100 }}
scenarios:
  - {{ type: single, model: {model} }}
""".format(model=next(iter(PricingCatalog.load().models)))


class WorkloadFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.workload = str(Path(tmp.name) / "workload.yaml")
        Path(self.workload).write_text(WORKLOAD)


class ClosedPipe(io.StringIO):
    """A stdout whose reader has gone: every write raises BrokenPipeError."""

    def write(self, text):
        raise BrokenPipeError(32, "Broken pipe")


def run_into_closed_pipe(args, *, unbuffered):
    """Run the CLI in a real process whose stdout is a pipe nobody reads.

    The read end is closed before the process starts, so its first write to
    the pipe fails with EPIPE whatever the timing. Returns (status, stderr).
    """
    read_end, write_end = os.pipe()
    os.close(read_end)
    env = dict(os.environ, PYTHONPATH=str(SRC))
    env.pop("PYTHONUNBUFFERED", None)
    cmd = [sys.executable] + (["-u"] if unbuffered else []) + ["-m", "mizanbench.cli"] + args
    try:
        proc = subprocess.run(cmd, stdout=write_end, stderr=subprocess.PIPE, text=True, env=env)
    finally:
        os.close(write_end)
    return proc.returncode, proc.stderr


class TestBrokenPipeInProcess(WorkloadFile):
    def run_main(self, argv):
        err = io.StringIO()
        with contextlib.redirect_stdout(ClosedPipe()), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, err.getvalue()

    def test_models_exits_quietly(self):
        code, err = self.run_main(["models"])
        self.assertEqual(err, "")
        self.assertEqual(code, 1)

    def test_simulate_exits_quietly(self):
        code, err = self.run_main(["simulate", self.workload])
        self.assertEqual(err, "")
        self.assertEqual(code, 1)


@unittest.skipIf(os.name == "nt", "a closed pipe is reported differently on Windows")
class TestBrokenPipeRealProcess(WorkloadFile):
    def assertQuiet(self, args, *, unbuffered):
        code, err = run_into_closed_pipe(args, unbuffered=unbuffered)
        self.assertEqual(err, "", f"expected nothing on stderr, got: {err!r}")
        self.assertEqual(code, 1)

    def test_models_unbuffered(self):
        # Each print() reaches the pipe at once, so the write fails inside main().
        self.assertQuiet(["models"], unbuffered=True)

    def test_models_buffered(self):
        # The output fits in Python's buffer, so the failure comes at the flush.
        self.assertQuiet(["models"], unbuffered=False)

    def test_simulate_unbuffered(self):
        self.assertQuiet(["simulate", self.workload], unbuffered=True)

    def test_simulate_buffered(self):
        self.assertQuiet(["simulate", self.workload], unbuffered=False)

    def test_a_reader_that_stays_is_unaffected(self):
        env = dict(os.environ, PYTHONPATH=str(SRC))
        proc = subprocess.run([sys.executable, "-m", "mizanbench.cli", "models"],
                              capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertIn("MizanBench pricing catalog", proc.stdout)


if __name__ == "__main__":
    unittest.main()

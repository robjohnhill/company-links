"""behave hooks: give every scenario `context.run(*args)` (see CLAUDE.md).

Locally and in PR checks the CLI runs from src/. In CI pre-prod and prod phases,
LINKS_CMD (e.g. "docker run --rm -v {workdir}:/work -w /work IMAGE") runs the
released image instead; {workdir} is replaced with the scenario's temp directory.
"""
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def before_scenario(context, scenario):
    context.workdir = Path(tempfile.mkdtemp(prefix="links-"))
    context.fixtures = ROOT / "tests" / "fixtures"

    def run(*args, env=None, timeout=300):
        tpl = os.environ.get("LINKS_CMD")
        if tpl:
            cmd = shlex.split(tpl.replace("{workdir}", str(context.workdir))) + [str(a) for a in args]
        else:
            cmd = [sys.executable, "-m", "links", *[str(a) for a in args]]
        full_env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), **(env or {})}
        return subprocess.run(cmd, cwd=context.workdir, env=full_env, capture_output=True,
                              text=True, timeout=timeout)

    context.run = run


def after_scenario(context, scenario):
    shutil.rmtree(context.workdir, ignore_errors=True)

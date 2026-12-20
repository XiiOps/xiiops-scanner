"""Run read-only gcloud / az commands and parse their JSON output.

Only list and show commands are used. A runner is any callable that takes the
argument list and returns parsed JSON, so tests can replace it.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any, Callable, List

Runner = Callable[[List[str]], Any]


class CliError(RuntimeError):
    pass


def _run(cmd: list[str], timeout: int = 180) -> Any:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError as e:  # pragma: no cover - depends on the machine
        raise CliError(f"{cmd[0]} is not installed") from e
    except subprocess.TimeoutExpired as e:  # pragma: no cover
        raise CliError(f"{' '.join(cmd[:4])}: timed out") from e
    if p.returncode != 0:
        first = next((ln.strip() for ln in p.stderr.splitlines() if ln.strip()), "error")
        raise CliError(first[:300])
    out = p.stdout.strip()
    return json.loads(out) if out else []


def gcloud_runner(args: list[str]) -> Any:
    return _run(["gcloud", *args, "--format=json", "--quiet"])


def az_runner(args: list[str]) -> Any:
    return _run(["az", *args, "-o", "json", "--only-show-errors"])


def available(tool: str) -> bool:
    return shutil.which(tool) is not None

"""Reverse engineering with Ghidra, without any MCP bridge.

Ultron runs Ghidra's own headless analyzer (`analyzeHeadless`, installed under the
data dir in `re/`) with a small script that writes plain text, then hands that text
to the model. Static analysis only: the program being studied is never started.

Meant for the user's own software, interoperability and ports. Everything it returns
comes from inside a binary, so the brain treats it as untrusted data (strings in a
file can hold sentences that read like instructions).
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

_SCRIPTS = Path(__file__).with_name("ghidra_scripts")
_MAX_BYTES = 300 * 1024 * 1024
_MAX_TEXT = 12000
_TIMEOUT = 900


def _root() -> Path:
    return get_config_dir() / "re"


def _ghidra() -> Path | None:
    hits = sorted(_root().glob("ghidra/ghidra_*/support/analyzeHeadless.bat"))
    return hits[-1] if hits else None


def _java() -> Path | None:
    hits = sorted(_root().glob("jdk/jdk-*"))
    return hits[-1] if hits else None


def _tool(name: str, description: str, props: dict[str, Any], need: list[str]):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": props, "required": need},
        },
    }


_PATH = {"type": "string", "description": "full path of the program or library file"}
TOOLS = [
    _tool(
        "re_overview",
        "Study a program file with Ghidra (static, it is never run): format, imports, "
        "function list and readable strings. Only for the user's own software, "
        "interoperability or a port they are making. Slow the first time (minutes).",
        {"path": _PATH},
        ["path"],
    ),
    _tool(
        "re_decompile",
        "Turn a function of a program file back into C with Ghidra (static). Give a "
        "name part or an address from re_overview. Same use limits as re_overview.",
        {"path": _PATH, "function": {"type": "string"}},
        ["path", "function"],
    ),
]
NAMES = {"re_overview", "re_decompile"}


def _analyze(path: str, function: str = "") -> str:
    tool, jdk = _ghidra(), _java()
    if not tool or not jdk:
        return "Ghidra or its JDK is not installed under the Ultron data folder (re/)."
    target = Path(path).expanduser()
    if not target.is_file():
        return f"No such file: {path}"
    if target.stat().st_size > _MAX_BYTES:
        return "That file is larger than 300 MB; pick the one binary to study."
    key = hashlib.sha256(str(target.resolve()).encode()).hexdigest()[:12]
    work = Path(tempfile.mkdtemp(prefix="ultron-re-"))
    out = work / "out.txt"
    cmd = [
        str(tool),
        str(work / "proj"),
        key,
        "-import",
        str(target),
        "-scriptPath",
        str(_SCRIPTS),
        "-postScript",
        "UltronDump.java",
        str(out),
        *([function] if function else []),
        "-deleteProject",
    ]
    (work / "proj").mkdir()
    env = {
        **os.environ,
        "JAVA_HOME": str(jdk),
        "PATH": f"{jdk / 'bin'};{os.environ['PATH']}",
    }
    try:
        subprocess.run(  # noqa: S603 -- Ghidra analyses the file; it never runs it
            cmd,
            env=env,
            timeout=_TIMEOUT,
            capture_output=True,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = out.read_text(encoding="utf-8", errors="replace") if out.exists() else ""
    except subprocess.TimeoutExpired:
        return "Ghidra took longer than 15 minutes; try a smaller file."
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return text[:_MAX_TEXT] or "Ghidra produced no output for that file."


def run(name: str, args: dict[str, Any], said: str) -> Any:
    path = str(args.get("path", "")).strip().strip('"')
    if not path:
        return "Which file?"
    if name == "re_decompile":
        text = _analyze(path, str(args.get("function", "")).strip() or "main")
    else:
        text = _analyze(path)
    return {"untrusted": f"output of Ghidra about {Path(path).name}", "data": text}

"""Self-dev (experimental, phase 0): Ultron changes its own code when you ask.

You ask for a feature; a planner model reads the code and writes a short plan;
Ultron reads it to you and waits. Only your own "go" starts the coding. A coder
model then works in a separate git worktree on its own branch (never the running
copy), following AGENTS.md. Ultron runs its own checks (protected files, ruff, the
tests it touched), commits on that branch and tells you what happened. Phase 0
never pushes or merges.

The agent is Claude Code run headless against OmniRoute (Anthropic-format endpoint),
in its own config folder, so it never sees the user's Claude login or settings.
ponytail: one job at a time; a queue when anyone needs two.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir
from ultron.core.utils import open_path

REPO = Path(__file__).resolve().parents[3]
HOME = get_config_dir() / "self-dev"
PLANNER = os.environ.get("ULTRON_DEV_PLANNER", "nvidia/moonshotai/kimi-k3.1-pro")
CODER = os.environ.get("ULTRON_DEV_CODER", "nvidia/minimaxai/minimax-m3.1-flash")
OMNIROUTE = os.environ.get("ULTRON_DEV_GATEWAY", "http://127.0.0.1:20128")
# The real binary, not the npm .cmd shim: a request passed through cmd.exe could inject.
CLAUDE = os.environ.get("ULTRON_DEV_CLAUDE") or str(
    Path(os.environ.get("APPDATA", ""))
    / "npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe"
)
# The agent may never change its own rules, the checks, CI, licences or lockfiles.
PROTECTED = re.compile(
    r"^(AGENTS\.md|scripts/regress\.py|\.github/|src/ultron/server/self_dev\.py"
    r"|LICENSE|NOTICE|uv\.lock|.*package-lock\.json|.*\.env)"
)
# Only the user's own words can approve: a model or a web page can't say "go" for them.
_GO = re.compile(r"\b(go|go ahead|yes|approve[d]?|proceed|do it|start coding|sim|confirma|autorizo|pode|faz isso|constrói|constroi)\b", re.I)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "self_dev",
            "description": (
                "Change Ultron's own code (experimental). action=start with the "
                "feature the user wants in Ultron itself: plans it, reads it out. "
                "action=go only when the user just approved that plan. action=status "
                "for progress of coding or self test, action=stop to cancel, "
                "action=test "
                "to run my regression checks on myself, action=report opens the last "
                "self-test report, action=list says what the self test checks, "
                "action=syscheck scores the PC and Ultron's health, "
                "action=apply merges a "
                "finished change into the running code (only when the user says apply)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "start",
                            "go",
                            "status",
                            "stop",
                            "test",
                            "report",
                            "list",
                            "syscheck",
                            "apply",
                            "note",
                        ],
                    },
                    "request": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
]
NAMES = {"self_dev"}
REVIEWER = os.environ.get("ULTRON_DEV_REVIEWER", PLANNER)
SKILLS = Path.home() / ".claude" / "skills"  # the user's ponytail / Karpathy skills


def _rules(*skills: str) -> str:
    """AGENTS.md plus the named skills, when this machine has them."""
    parts = [(REPO / "AGENTS.md").read_text(encoding="utf-8")]
    for name in skills:
        f = SKILLS / name / "SKILL.md"
        if f.exists():
            parts.append(f.read_text(encoding="utf-8"))
    return "\n\n".join(parts)


_job: dict[str, Any] = {}
_lock = threading.Lock()
_SAVED = HOME / "job.json"  # a job waiting on the user survives "restart yourself"


def _save() -> None:
    keep = {k: str(v) if k == "dir" else v for k, v in _job.items() if k != "proc"}
    HOME.mkdir(parents=True, exist_ok=True)
    _SAVED.write_text(json.dumps(keep), encoding="utf-8")


def _load() -> None:
    try:
        saved = json.loads(_SAVED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if saved.get("state") in ("awaiting_go", "done", "failed", "applied"):
        _job.update(saved, dir=Path(saved["dir"]))  # mid-run jobs died with the restart


def _say(text: str) -> None:
    from ultron.server import assistant_tools

    _save()  # every milestone is spoken, so every milestone is saved
    assistant_tools.push_event("selfdev", text)


def _git(*args: str, cwd: Path = REPO) -> str:
    out = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8"
    )
    if out.returncode:
        raise RuntimeError(out.stderr.strip()[:300])
    return out.stdout


def _kill(proc: subprocess.Popen) -> None:
    """End the agent and everything it started (a test run it left behind, say)."""
    if proc.poll() is None:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True
        )


def _claude(
    prompt: str, model: str, tools: str, allowed: str, timeout: int, rules: str
) -> str:
    """One headless Claude Code run inside the job's worktree, on an OmniRoute model."""
    wt = _job["dir"]
    env = {
        **os.environ,
        "ANTHROPIC_BASE_URL": OMNIROUTE,
        "ANTHROPIC_AUTH_TOKEN": "omniroute",
        "ANTHROPIC_MODEL": model,
        "ANTHROPIC_SMALL_FAST_MODEL": model,
        "CLAUDE_CONFIG_DIR": str(HOME / "claude-config"),
        "DISABLE_TELEMETRY": "1",
        "PYTHONPATH": str(
            wt / "src"
        ),  # tests import this checkout, not the running one
    }
    for k in [k for k in env if k.endswith(("_API_KEY", "_TOKEN", "_PASSWORD"))]:
        if k != "ANTHROPIC_AUTH_TOKEN":
            env.pop(k)  # the agent never sees the user's secrets
    # Fixed argv, no shell: the prompt is one argument, never parsed by a shell.
    proc = subprocess.Popen(  # nosemgrep
        [  # nosemgrep
            CLAUDE,
            "-p",
            prompt,
            "--append-system-prompt",
            rules,
            "--permission-mode",
            "acceptEdits",
            "--tools",
            tools,
            "--allowedTools",
            allowed,
            "--max-turns",
            "40",  # a cheap model can loop: cap it
        ],
        cwd=wt,
        env=env,
        stdin=subprocess.DEVNULL,  # else it waits 3 s for piped input
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,  # gateway/model warnings must not be read aloud
        text=True,
        encoding="utf-8",
    )
    _job["proc"] = proc
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(proc)
        raise RuntimeError(f"o agente passou de {timeout // 60} minutos, senhor") from None
    if _job.get("state") == "stopped":
        raise RuntimeError("stopped")
    return out.strip()


def _checks(wt: Path) -> tuple[bool, list[str]]:
    """Ultron's own gate: it never takes the agent's word that the change is fine."""
    changed = [
        line[3:].strip().strip('"')
        for line in _git("status", "--porcelain", "-uall", cwd=wt).splitlines()
    ]
    notes, ok = [f"Alterado, senhor: {', '.join(changed) or 'nada'}."], bool(changed)
    bad = [f for f in changed if PROTECTED.match(f)]
    if bad:
        return False, notes + [f"Recusado, senhor: tocou em arquivos protegidos {bad}."]
    py = [f for f in changed if f.endswith(".py") and (wt / f).exists()]
    py_exe = str(REPO / ".venv" / "Scripts" / "python.exe")
    if py:
        for cmd in (["check"], ["format", "--check"]):
            r = subprocess.run(
                ["uvx", "ruff", *cmd, *py], cwd=wt, capture_output=True, text=True
            )
            ok &= r.returncode == 0
            notes.append(f"ruff {cmd[0]}: {'passou' if not r.returncode else 'FALHOU'}")
    tests = [f for f in py if f.startswith("tests/")]
    if tests:
        r = subprocess.run(
            [py_exe, "-m", "pytest", "-q", "-p", "no:cacheprovider", *tests],
            cwd=wt,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(wt / "src")},
        )
        ok &= r.returncode == 0
        tail = (r.stdout.strip().splitlines() or ["?"])[-1]
        notes.append(f"testes: {tail}")
    else:
        notes.append("Nenhum teste foi adicionado ou alterado, senhor.")
    if any(f.startswith("frontend/") for f in changed):
        notes.append("Arquivos de frontend alterados, senhor: tipos não verificados na fase 0.")
    return ok, notes


def _plan() -> None:
    _job["plan"] = _claude(
        "Plan this change to Ultron (this repository), do not edit anything: "
        f"{_job['request']}\n\nRead the relevant code first. Reply in Brazilian Portuguese, addressing the user as senhor, with at most 6 "
        "short plain steps naming the files, then one line with the main risk. "
        "No code blocks: this is read aloud.",
        PLANNER,
        tools="Read,Grep,Glob",
        allowed="Read,Grep,Glob",
        timeout=600,
        rules=_rules("karpathy-guidelines", "ponytail"),
    )
    _job["state"] = "awaiting_go"
    plan = _job["plan"][:900]
    plan = plan[: plan.rfind(".") + 1] or plan  # end on a whole sentence
    _say(f"Aqui está meu plano, senhor. {plan} Diga sim para construir, ou pare.")


def _review(wt: Path) -> str:
    """A second model reviews the diff: bugs, security, over-engineering."""
    _git("add", "-N", ".", cwd=wt)  # new files show up in the diff
    diff = _git("diff", cwd=wt)[:30000]
    return _claude(
        f"Review this change to Ultron. The request was: {_job['request']}\n\n"
        "Check it for bugs, security problems (AGENTS.md) and over-engineering "
        "(ponytail-review). Read the code around it if you need to. Reply with "
        "APPROVE on the first line if it is ready, otherwise CHANGES on the first "
        f"line, then at most 5 numbered fixes.\n\n{diff}",
        REVIEWER,
        tools="Read,Grep,Glob",
        allowed="Read,Grep,Glob",
        timeout=900,
        rules=_rules("karpathy-guidelines", "ponytail", "ponytail-review"),
    )


def _build() -> None:
    wt = _job["dir"]
    py_exe = (REPO / ".venv" / "Scripts" / "python.exe").as_posix()
    task = f"Implement this change: {_job['request']}\n\nAgreed plan:\n{_job['plan']}"
    for round_ in range(2):  # code, review, one round of fixes, review again
        _job["state"] = "coding"
        _job["agent"] = _claude(
            f"{task}\n\nAdd or update one small test as tests/test_<name>.py. Run "
            f"it with: {py_exe} -m pytest -q -p no:cacheprovider <test file> "
            "(PYTHONPATH already points here; never edit sys.path). Run only that "
            "test file, never the whole suite: Ultron runs the rest of the checks "
            "itself. Finish with a 3-line summary.",
            CODER,
            tools="Read,Edit,Write,Grep,Glob,Bash",
            allowed=(
                "Read,Edit,Write,Grep,Glob,Bash(uvx ruff:*),"
                f"Bash({py_exe} -m pytest -q -p no:cacheprovider tests/test_:*)"
            ),
            timeout=1500,
            rules=_rules("karpathy-guidelines", "ponytail"),
        )
        _job["state"] = "reviewing"
        _job["review"] = _review(wt)
        if _job["review"].lstrip().upper().startswith("APPROVE") or round_:
            break
        task = (
            "A reviewer asked for these fixes to your change (already in the working "
            f"tree) for: {_job['request']}\n\n{_job['review']}"
        )
    approved = _job["review"].lstrip().upper().startswith("APPROVE")
    _job["state"] = "checking"
    ok, notes = _checks(wt)
    notes.append("O revisor aprovou, senhor." if approved else "O revisor ainda quer alterações, senhor.")
    _job["checks"] = notes
    if ok:
        _git("add", "-A", cwd=wt)
        _git("commit", "-qm", f"Self-dev: {_job['request'][:60]}", cwd=wt)
    _job["state"] = "done" if ok and approved else "failed"
    _say(
        f"{'Pronto, senhor' if ok and approved else 'Terminei, senhor, mas não está pronto'}. "
        f"{' '.join(notes)} Está na branch {_job['branch']}, sem push."
    )


def _run(step) -> None:
    try:
        step()
    except Exception as exc:
        if _job.get("state") != "stopped":
            _job["state"] = "failed"
            _job["error"] = str(exc)
            _say(f"Auto-desenvolvimento parado, senhor: {exc}")


def start(request: str) -> str:
    with _lock:
        if _job.get("state") in (
            "planning",
            "awaiting_go",
            "coding",
            "reviewing",
            "checking",
        ):
            return "Já estou trabalhando numa alteração, senhor. Pergunte o status, ou pare."
        jid = time.strftime("%Y%m%d-%H%M%S")
        slug = re.sub(r"[^a-z0-9]+", "-", request.lower())[:30].strip("-") or "change"
        wt = HOME / "jobs" / jid
        branch = f"ultron-self/{slug}-{jid}"
        wt.parent.mkdir(parents=True, exist_ok=True)
        _git("worktree", "add", "-q", "-b", branch, str(wt), "HEAD")
        _job.clear()
        _job.update(
            id=jid,
            request=request,
            dir=wt,
            branch=branch,
            state="planning",
            at=time.time(),
        )
    threading.Thread(target=_run, args=(_plan,), daemon=True, name="self-dev").start()
    return "Planejando essa alteração agora, senhor; leio o plano para o senhor em um ou dois minutos."


def go(said: str) -> str:
    if _job.get("state") != "awaiting_go":
        return "Não há plano esperando aprovação, senhor."
    if not _GO.search(said or ""):
        return "Preciso que o senhor mesmo diga sim antes de eu alterar meu código."
    _job["state"] = "coding"
    _save()
    threading.Thread(target=_run, args=(_build,), daemon=True, name="self-dev").start()
    return "Construindo agora numa cópia separada do meu código, senhor. Aviso quando terminar."


def note(text: str) -> str:
    """Add the user's extra wish to the change before it is coded."""
    if _job.get("state") not in ("planning", "awaiting_go"):
        return "Não há alteração esperando para ser programada, senhor."
    _job["request"] += f" Also: {text[:300]}"
    return "Anotado, senhor; sigo isso quando programar."


def apply(said: str) -> str:
    """Merge a finished, checked job into the running code: only on the user's word."""
    if _job.get("state") != "done":
        return "Não há alteração pronta para aplicar, senhor."
    if not re.search(r"\b(apply|merge|install|yes|aplica|aplicar|sim|confirma)\b", said or "", re.I):
        return "Preciso que o senhor mesmo diga aplica antes de eu alterar meu código em execução."
    if _git("status", "--porcelain", "--untracked-files=no").strip():
        return "Meu código em execução tem alterações sem commit, senhor, então não vou mesclar por cima."
    _git(
        "merge",
        "--no-ff",
        "-qm",
        f"Apply self-dev: {_job['request'][:60]}",
        _job["branch"],
    )
    _job["state"] = "applied"
    _save()
    return "Aplicado ao meu código em execução, senhor. Diga reinicia para carregar."


def stop() -> str:
    if not _job or _job.get("state") in ("done", "failed", "stopped"):
        return "Nada está rodando, senhor."
    _job["state"] = "stopped"
    if p := _job.get("proc"):
        _kill(p)
    return f"Parei, senhor. O trabalho até aqui fica na branch {_job['branch']}."


REPORT = HOME / "last-self-test.txt"
_test: dict[str, Any] = {}  # the running or last self-test


def _last_total() -> int:
    """Checks in the last run: the yardstick for a real percentage."""
    try:
        return int(re.search(r"(\d+) (?:checks|verificações)", REPORT.read_text("utf-8"))[1])
    except (OSError, TypeError):
        return 0


def selftest() -> str:
    """Run the quick regression check on the running code; progress and a report."""
    if _test.get("state") == "running":
        return test_line()
    _test.clear()
    _test.update(
        state="running", at=time.time(), done=0, failed=[], section="start", checks=[]
    )
    _test["total"] = _last_total()

    def work() -> None:
        lines: list[str] = []
        try:
            proc = subprocess.Popen(
                [str(REPO / ".venv" / "Scripts" / "python.exe"), "-u"]
                + ["scripts/regress.py", "--quick"],
                cwd=REPO,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            for line in proc.stdout or []:
                lines.append(line.rstrip())
                item = line.strip()
                if item.startswith(("PASS", "FAIL")):
                    _test["done"] += 1
                    _test["checks"].append(
                        {
                            "name": item[4:].strip().split("  ")[0],
                            "ok": item.startswith("PASS"),
                            "section": _test["section"],
                        }
                    )
                    if item.startswith("FAIL"):
                        _test["failed"].append(item[4:].strip())
                elif item and not line.startswith(" "):
                    _test["section"] = item  # "Sanity", "Live (running Ultron)"
            ok = proc.wait() == 0
        except Exception as exc:
            ok = False
            _test["failed"].append(f"não consegui rodar, senhor: {exc}")
        took = time.time() - _test["at"]
        _test.update(state="passed" if ok else "failed", took=took, end=time.time())
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(
            f"Autoteste {time.ctime()}: {_test['done']} verificações, "
            f"{len(_test['failed'])} falharam, {took:.0f} s\n\n" + "\n".join(lines),
            encoding="utf-8",
        )
        _say(test_line())

    threading.Thread(target=work, daemon=True, name="self-test").start()
    total = _test["total"]
    return (
        f"Rodando minhas verificações de regressão agora, senhor, cerca de {total}; "
        "pergunte o progresso quando quiser."
        if total
        else "Rodando minhas verificações de regressão agora, senhor; pergunte o progresso quando quiser."
    )


def test_line() -> str:
    """The self-test in one spoken sentence: progress while running, then the report."""
    if not _test:
        return ""
    t, done, bad = _test, _test["done"], _test["failed"]
    if t["state"] == "running":
        pct = f", cerca de {min(99, 100 * done // t['total'])}%" if t["total"] else ""
        return (
            f"Meu autoteste está rodando, senhor: {done} verificações feitas{pct}, agora em "
            f"{t['section']}, {time.time() - t['at']:.0f} segundos."
        )
    if t["state"] == "passed":
        return (
            f"Autoteste passou, senhor: todas as {done} verificações boas em {t['took']:.0f} segundos "
            "(lint, formato, tipos, imports e o servidor ao vivo). "
            "Diga mostra o relatório para ver cada verificação."
        )
    return (
        f"Autoteste falhou, senhor: {len(bad)} de {done} verificações falharam: "
        f"{'; '.join(bad[:3])}. Diga mostra o relatório para ver cada verificação."
    )


def checklist() -> str:
    """What the self test checks, from the last run (or the script's groups)."""
    groups: dict[str, list[str]] = {}
    section = ""
    try:
        for line in REPORT.read_text("utf-8").splitlines()[2:]:
            item = line.strip()
            if item.startswith(("PASS", "FAIL")):
                name = re.sub(r"\s+@ \w+.*|^GET ", "", item[4:].strip().split("  ")[0])
                groups.setdefault(section, []).append(name)
            elif item and not line.startswith(" ") and item != "ALL GOOD":
                section = re.sub(r"\s*\(.*\)", "", item)
    except OSError:
        pass
    if not groups:
        return (
            "Meu autoteste verifica o CI do GitHub, depois lint, formatação, tipos TypeScript "
            "e imports, depois o servidor ao vivo: saúde, o HUD, seus endpoints, as "
            "proteções de segurança, o cérebro e a voz, senhor. Diga roda para começar."
        )
    total = sum(len(v) for v in groups.values())
    parts = [f"{k}: {', '.join(v)}" for k, v in groups.items()]
    return (
        f"Rodo {total} verificações em {len(groups)} grupos, senhor. "
        + ". ".join(parts)
        + ". Diga roda o autoteste para começar, senhor."
    )


_health: dict[str, Any] = {}  # the last system check


def syscheck() -> str:
    """Score the PC and Ultron itself (0-100 each) and say the weakest spot."""
    import psutil

    from ultron.server import ultron_brain

    st = ultron_brain.machine_stats(sample=0.5)
    items = [
        ("folga de CPU", 100 - st["cpu"], f"{st['cpu']:.0f}% ocupado"),
        (
            "memória livre",
            100 - 100 * st["ram_used"] / st["ram_total"],
            f"{st['ram_used']} de {st['ram_total']} GB usados",
        ),
    ]
    if gpu := st.get("gpu"):
        items.append(("folga de GPU", 100 - gpu["util"], f"{gpu['util']:.0f}% ocupado"))
        items.append(
            (
                "memória de GPU livre",
                100 - 100 * gpu["vram_used"] / gpu["vram_total"],
                f"{gpu['vram_used']} de {gpu['vram_total']} GB usados",
            )
        )
    disk = psutil.disk_usage(Path.home().anchor)
    items.append(("disco livre", 100 - disk.percent, f"{disk.free / 2**30:.0f} GB livres"))
    if (bat := psutil.sensors_battery()) is not None:
        items.append(("bateria", bat.percent, "carregando" if bat.power_plugged else ""))
    try:  # the cloud brain's gateway answers
        import httpx

        if httpx.get(f"{OMNIROUTE}/v1/models", timeout=3).status_code >= 500:
            raise RuntimeError  # any answer (even 401: needs a key) means it's up
        items.append(("ligação do cérebro", 100, "OmniRoute no ar"))
    except Exception:
        items.append(("ligação do cérebro", 0, "OmniRoute fora: reserva local"))
    if ms := st["reply_ms"]:
        items.append(
            (
                "velocidade do cérebro",
                max(0, min(100, 100 - (ms - 1500) / 100)),
                f"{ms / 1000:.1f} s",
            )
        )
    if _test.get("done") and _test["state"] != "running":
        ok = sum(c["ok"] for c in _test.get("checks", [])) or (
            _test["done"] - len(_test["failed"])
        )
        items.append(("autoteste", 100 * ok / _test["done"], _test["state"]))
    scored = [
        {"name": n, "score": round(max(0, min(100, v))), "detail": d}
        for n, v, d in items
    ]
    overall = round(sum(i["score"] for i in scored) / len(scored))
    _health.clear()
    _health.update(score=overall, items=scored, at=time.time())
    weak = min(scored, key=lambda i: i["score"])
    return (
        f"Verificação do sistema, senhor: {overall}% saudável em {len(scored)} verificações. "
        + (
            f"O ponto mais fraco é {weak['name'].lower()}, com {weak['score']}%, {weak['detail']}, senhor."
            if weak["score"] < 60
            else "Tudo parece bem, senhor."
        )
        + " Os detalhes estão no painel Sistema, senhor."
    )


def activity() -> str:
    """What Ultron is doing in the background right now, for its own prompt."""
    parts = []
    if _job.get("state"):
        parts.append(
            f"Tarefa de auto-desenvolvimento '{_job.get('request', '')[:80]}' está {_job['state']}, senhor"
            + (f" ({_job['error']})" if _job.get("error") else "")
            + "."
        )
    if _test and (_test["state"] == "running" or time.time() - _test["end"] < 3600):
        parts.append(test_line())
    return " ".join(parts)


def waiting() -> bool:
    return _job.get("state") == "awaiting_go"


def board() -> dict[str, Any]:
    """Self test and system check, for the HUD."""
    test = {k: v for k, v in _test.items() if k != "failed"} if _test else None
    return {"test": test, "health": _health or None}


def status() -> dict[str, Any]:
    keys = ("id", "request", "state", "branch", "plan", "review", "checks", "error")
    return {k: _job[k] for k in keys if k in _job}


def run(name: str, args: dict[str, Any], said: str) -> str:
    action = args.get("action")
    if action == "start":
        return start(str(args.get("request") or said)[:500])
    if action == "go":
        return go(said)
    if action == "apply":
        return apply(said)
    if action == "note":
        return note(str(args.get("request") or said))
    if action == "stop":
        return stop()
    if action == "test":
        return selftest()
    if action == "list":
        return checklist()
    if action == "syscheck":
        return syscheck()
    if action == "report" and REPORT.exists():
        open_path(REPORT)  # our own report file, in the default text viewer
        return test_line() or "Abri meu último relatório de autoteste, senhor."
    return activity() or "Nada está rodando agora, senhor."


_load()

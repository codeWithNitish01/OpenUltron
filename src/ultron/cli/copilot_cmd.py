"""``ultron copilot`` -- console session copilot for coders.

Point it at a window (a RustDesk/TeamViewer shell, a terminal, an IDE), let it
watch on an interval, and read its next-best-action proposals. Nothing is
typed into the session without a per-action yes.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.table import Table

console = Console()

_NEXT_ACTION_PROMPT = """You are a careful pair-programming copilot watching a
developer's console session.

Given the window text below, decide the next best action. Reply with ONLY a JSON array
(no prose, no code fences). Each item is an object:
  {"kind": "type|keys|click|mcp", "text": "...", "description": "why", "payload": {...}}
- "type": text to send to the shell (a command the developer can review).
- "keys": a key combo such as "ctrl+c".
- "click": payload {"x": <int>, "y": <int>}.
- "mcp": payload {"tool": "<tool name>", "arguments": {...}} for an attached MCP server.
Prefer read-only inspection commands. Never propose passwords, tokens, API keys or
private key material. If there is nothing useful to do, reply with [].
"""


def _settings():
    from ultron.core.config import load_config
    from ultron.session_copilot import CopilotSettings

    return CopilotSettings.from_config(load_config())


def _persist(key: str, value: object) -> None:
    """Write one ``[session_copilot]`` value into config.toml.

    Same storage the ``ultron config set`` command uses, without going
    through Click so the value is already typed.
    """
    import tomlkit

    from ultron.core.config import DEFAULT_CONFIG_DIR, validate_config_key

    validate_config_key(key)
    path = Path(os.environ.get("OPENJARVIS_CONFIG", DEFAULT_CONFIG_DIR / "config.toml"))
    doc = (
        tomlkit.parse(path.read_text(encoding="utf-8"))
        if path.exists()
        else tomlkit.document()
    )
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    node = doc
    parts = key.split(".")
    for part in parts[:-1]:
        if part not in node:
            node.add(part, tomlkit.table())
        node = node[part]
    node[parts[-1]] = value
    path.write_text(tomlkit.dumps(doc), encoding="utf-8")


@click.group()
def copilot() -> None:
    """Watch a console/remote-desktop window and propose next actions."""


@copilot.command("windows")
@click.option("--title", default="", help="Only titles containing this text.")
@click.option("--process", default="", help="Only processes containing this name.")
def windows_cmd(title: str, process: str) -> None:
    """List visible top-level windows you can target."""
    from ultron.session_copilot import enumerate_windows, filter_windows

    rows = filter_windows(enumerate_windows(), title=title, process=process)
    if not rows:
        console.print("[yellow]No matching visible windows.[/yellow]")
        return
    table = Table(show_header=True, header_style="cyan")
    table.add_column("#", justify="right")
    table.add_column("Title", style="white")
    table.add_column("Process", style="green")
    table.add_column("Handle", style="dim")
    for i, window in enumerate(rows, 1):
        table.add_row(str(i), window.title, window.process, str(window.handle))
    console.print(table)


@copilot.command("target")
@click.argument("title", required=False)
@click.option(
    "--process", default=None, help="Process name filter (e.g. RustDesk.exe)."
)
@click.option("--interval", type=int, default=None, help="Minutes between checks.")
@click.option("--clear", is_flag=True, help="Forget the saved target.")
def target_cmd(
    title: Optional[str], process: Optional[str], interval: Optional[int], clear: bool
) -> None:
    """Save the window to watch (title and/or process filter)."""
    if clear:
        _persist("session_copilot.target_title", "")
        _persist("session_copilot.target_process", "")
    if title is not None:
        _persist("session_copilot.target_title", title)
    if process is not None:
        _persist("session_copilot.target_process", process)
    if interval is not None:
        if interval < 1:
            raise click.BadParameter("interval must be at least 1 minute")
        _persist("session_copilot.interval_minutes", interval)
    if not any([clear, title, process is not None, interval is not None]):
        raise click.UsageError("give a title, --process, --interval or --clear")
    _show_target()


def _show_target() -> None:
    settings = _settings()
    console.print(
        f"target: title={settings.target_title!r} process={settings.target_process!r}"
    )
    console.print(f"interval: every {settings.interval_minutes} minutes")
    if settings.kanban_command:
        console.print(f"kanban: {settings.kanban_command}")
    if settings.mcp_servers:
        console.print("mcp: configured")


@copilot.command("show")
def show_cmd() -> None:
    """Show the saved target and interval."""
    _show_target()


def _engine_proposer(config):
    """Build a propose() backed by the configured Ultron engine."""
    from ultron.core.types import Message, Role
    from ultron.engine import get_engine
    from ultron.session_copilot import parse_proposals

    model = config.intelligence.default_model or None
    engine_key = config.intelligence.preferred_engine or None
    engine = get_engine(config, engine_key, model=model)
    if engine is None:
        raise click.ClickException(
            "No inference engine available. "
            "Start one (e.g. ollama serve) or configure a cloud key."
        )

    def propose(snapshot):
        messages = [
            Message(
                role=Role.USER,
                content=_NEXT_ACTION_PROMPT + "\n\n" + snapshot.as_prompt_block(),
            )
        ]
        result = engine.generate(messages, model=model)
        return parse_proposals(result.get("content", ""))

    return propose


@copilot.command("run")
@click.option(
    "--interval", type=int, default=None, help="Override minutes between checks."
)
@click.option("--once", is_flag=True, help="Run a single check and exit.")
@click.option(
    "--approve",
    is_flag=True,
    help="Ask before each proposed action (without it the copilot only proposes).",
)
@click.option("--screenshot", is_flag=True, help="Also save a screenshot each check.")
@click.option("--mcp-servers", default=None, help="MCP servers JSON or file path.")
@click.option(
    "--kanban-command", default=None, help="Command used to list the kanban board."
)
def run_cmd(
    interval: Optional[int],
    once: bool,
    approve: bool,
    screenshot: bool,
    mcp_servers: Optional[str],
    kanban_command: Optional[str],
) -> None:
    """Start the watch loop (Ctrl+C stops it)."""
    from ultron.core.config import load_config
    from ultron.core.paths import get_config_dir
    from ultron.session_copilot import (
        ApprovalGate,
        CopilotSettings,
        SessionCopilot,
        SuggestionLog,
    )
    from ultron.session_copilot.mcp_bridge import attach_from_config

    config = load_config()
    settings = CopilotSettings.from_config(config)
    if interval is not None:
        settings.interval_minutes = max(1, interval)
    if mcp_servers is not None:
        settings.mcp_servers = mcp_servers
    if kanban_command is not None:
        settings.kanban_command = kanban_command
    if screenshot:
        settings.screenshot = True
    if not settings.target_title and not settings.target_process:
        raise click.ClickException(
            "No target yet. Run `ultron copilot target <title> [--process NAME]` first."
        )

    bridge = None
    if settings.mcp_servers:
        bridge = attach_from_config(settings.mcp_servers, config_dir=config._config_dir)
        for name, reason in bridge.unavailable():
            console.print(f"[yellow]MCP server {name!r} unavailable:[/yellow] {reason}")
        if bridge.tool_names():
            console.print(f"[green]MCP tools:[/green] {', '.join(bridge.tool_names())}")

    def approver(proposal):
        console.print(f"[bold]Proposed:[/bold] {proposal.summary()}")
        return click.confirm("Run this action in the session?", default=False)

    gate = ApprovalGate(approver if approve else None)
    log = SuggestionLog(get_config_dir() / "session_copilot" / "log.jsonl")
    copilot_loop = SessionCopilot(
        settings,
        propose=_engine_proposer(config),
        gate=gate,
        mcp_bridge=bridge,
        log=log,
        screenshot_dir=(get_config_dir() / "session_copilot" / "shots")
        if settings.screenshot
        else None,
    )
    console.print(
        f"[cyan]Watching[/cyan] title={settings.target_title!r} "
        f"process={settings.target_process!r} every {settings.interval_minutes}m "
        f"({'approve actions' if approve else 'propose only'})"
    )
    ticks = 0
    try:
        ticks = copilot_loop.run(max_ticks=1 if once else None)
    except KeyboardInterrupt:
        copilot_loop.stop()
    finally:
        if bridge is not None:
            bridge.close()
    last = copilot_loop.last
    if last is not None:
        console.print(f"[dim]{last.status}[/dim]")
        for line in last.suggestions:
            console.print(f"- {line}")
        for line in last.executed:
            console.print(f"[green]{line}[/green]")
        for line in last.denied:
            console.print(f"[yellow]{line}[/yellow]")
        if last.kanban is not None:
            if not last.kanban.available:
                console.print(f"[dim]kanban: {last.kanban.error}[/dim]")
            elif last.kanban.pending:
                console.print("[bold]Kanban pending:[/bold]")
                for item in last.kanban.pending:
                    console.print(f"- {item}")
            else:
                console.print("[dim]kanban: nothing pending[/dim]")
    console.print(f"[dim]{ticks} check(s), log: {log.path}[/dim]")


@copilot.command("mcp")
@click.option("--servers", default="", help="MCP servers JSON or file path.")
@click.option("--call", "tool_name", default="", help="Call a discovered tool by name.")
@click.option("--args", "args_json", default="{}", help="JSON arguments for --call.")
def mcp_cmd(servers: str, tool_name: str, args_json: str) -> None:
    """List attached MCP servers and their runtime-discovered tools.

    Orca does not expose an MCP server for session control yet; once it does,
    add it with --servers '{"name": "orca", "command": "orca", "args": ["mcp"]}'
    (or in [session_copilot].mcp_servers). Nothing here is Orca-specific: the
    tools are whatever the server reports.
    """
    from ultron.core.config import load_config
    from ultron.session_copilot.mcp_bridge import attach_from_config

    raw = servers or _settings().mcp_servers
    if not raw:
        raise click.ClickException(
            "No MCP servers configured. Pass --servers JSON or set "
            "session_copilot.mcp_servers."
        )
    config = load_config()
    bridge = attach_from_config(raw, config_dir=config._config_dir)
    try:
        table = Table(show_header=True, header_style="cyan")
        table.add_column("Server")
        table.add_column("Status")
        table.add_column("Tools")
        for server in bridge.servers:
            status = (
                "[green]attached[/green]"
                if server.available
                else f"[yellow]{server.error}[/yellow]"
            )
            table.add_row(server.spec.name, status, ", ".join(server.tools) or "-")
        console.print(table)
        if tool_name:
            try:
                arguments = json.loads(args_json)
            except json.JSONDecodeError as exc:
                raise click.BadParameter(f"--args is not JSON: {exc}") from exc
            result = bridge.call_tool(tool_name, arguments)
            console.print_json(data=result)
    finally:
        bridge.close()


__all__ = ["copilot"]

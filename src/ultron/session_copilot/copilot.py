"""The session copilot loop: capture, propose, approve, log.

Every tick:

1. pick the target window (title/process filter);
2. capture its text (and optionally a screenshot);
3. ask the model for the next best action;
4. for each proposed action, ask the approval gate -- no action runs
   without a per-action yes, and secrets are refused outright;
5. when no action was proposed, check the kanban board instead;
6. append the whole outcome to the suggestion log with a timestamp.

The loop is a plain stop-flag thread (``run`` blocks, ``stop`` is safe from
another thread) because the copilot is a foreground CLI, not a scheduled job;
the ``wait`` hook makes the interval logic testable with a fake clock.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from ultron.session_copilot.approval import (
    ACTION_KINDS,
    ActionProposal,
    ApprovalGate,
    redact,
)
from ultron.session_copilot.capture import (
    SessionSnapshot,
    capture_window,
    execute_action,
)
from ultron.session_copilot.kanban import KanbanReport, check_kanban
from ultron.session_copilot.window_target import (
    WindowInfo,
    enumerate_windows,
    select_target,
)

logger = logging.getLogger(__name__)

# Anything the copilot waits on or reads the time from is injectable, so the
# interval/stop tests run instantly with a fake clock.
NowFn = Callable[[], datetime]
WaitFn = Callable[[float], Any]
ProposeFn = Callable[[SessionSnapshot], Any]
CaptureFn = Callable[[WindowInfo], SessionSnapshot]
WindowsFn = Callable[[], list[WindowInfo]]
ExecuteFn = Callable[[ActionProposal, WindowInfo], str]
KanbanFn = Callable[..., KanbanReport]


@dataclass(slots=True)
class CopilotSettings:
    """Copilot tuning, mirrored from ``[session_copilot]`` in config.toml."""

    target_title: str = ""
    target_process: str = ""
    interval_minutes: int = 60
    kanban_command: str = ""
    mcp_servers: str = ""
    propose_only: bool = True
    screenshot: bool = False

    @property
    def interval_seconds(self) -> float:
        """Seconds between ticks; a zero/negative interval is clamped to 1s."""
        return max(1.0, float(self.interval_minutes) * 60.0)

    @classmethod
    def from_config(cls, config: Any) -> "CopilotSettings":
        """Read ``config.session_copilot`` (duck-typed for tests)."""
        section = getattr(config, "session_copilot", None)
        if section is None:
            return cls()
        known = {f.name for f in fields(cls)}
        values = {
            name: getattr(section, name) for name in known if hasattr(section, name)
        }
        return cls(**values)


@dataclass(slots=True)
class ProposalBatch:
    """The model's answer: free-form suggestions plus executable actions."""

    suggestions: list[str] = field(default_factory=list)
    actions: list[ActionProposal] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class TickResult:
    """Outcome of one copilot tick, also returned by ``run`` callbacks."""

    status: str
    window: Optional[WindowInfo] = None
    suggestions: tuple[str, ...] = ()
    executed: tuple[str, ...] = ()
    denied: tuple[str, ...] = ()
    kanban: Optional[KanbanReport] = None
    error: str = ""


_JSON_ARRAY = re.compile(r"\[.*\]", re.S)
_JSON_OBJECT = re.compile(r"\{.*\}", re.S)


def _proposal_from_mapping(item: dict[str, Any]) -> ActionProposal | str | None:
    kind = str(item.get("kind") or item.get("action") or "").strip().lower()
    description = str(item.get("description") or "").strip()
    text = str(item.get("text") or item.get("input") or "").strip()
    payload = item.get("payload")
    if not isinstance(payload, dict):
        payload = {}
    if kind in ACTION_KINDS:
        return ActionProposal(
            kind=kind,
            text=text,
            description=description or text or kind,
            payload=payload,
        )
    # A note is not an action: keep it as a suggestion only.
    return description or text or None


def parse_proposals(text: str) -> ProposalBatch:
    """Turn a model reply into a :class:`ProposalBatch`.

    Accepts a JSON array (optionally fenced or embedded in prose) of objects
    like ``{"kind": "type", "text": "ls", "description": "list files"}``, or
    ``{"suggestions": [...], "actions": [...]}``. Anything that is not a
    recognised action becomes a suggestion; a plain-text reply is one
    suggestion. Never raises.
    """
    batch = ProposalBatch()
    raw = (text or "").strip()
    if not raw:
        return batch

    data: Any = None
    candidates = [raw]
    fenced = re.search(r"```(?:json)?\s*(.*?)```", raw, re.S)
    if fenced:
        candidates.insert(0, fenced.group(1).strip())
    array = _JSON_ARRAY.search(raw)
    if array:
        candidates.append(array.group(0))
    obj = _JSON_OBJECT.search(raw)
    if obj:
        candidates.append(obj.group(0))
    for candidate in candidates:
        try:
            data = json.loads(candidate)
            break
        except (json.JSONDecodeError, ValueError):
            continue

    if isinstance(data, dict):
        for note in data.get("suggestions", []) or []:
            note = str(note).strip()
            if note:
                batch.suggestions.append(note)
        items = data.get("actions", []) or []
    elif isinstance(data, list):
        items = data
    else:
        items = []

    for item in items:
        if isinstance(item, str):
            if item.strip():
                batch.suggestions.append(item.strip())
            continue
        if not isinstance(item, dict):
            continue
        parsed = _proposal_from_mapping(item)
        if isinstance(parsed, ActionProposal):
            batch.actions.append(parsed)
            if item.get("description"):
                batch.suggestions.append(str(item["description"]).strip())
        elif parsed:
            batch.suggestions.append(parsed)

    if not batch.suggestions and not batch.actions:
        batch.suggestions.append(raw)
    return batch


def _redact_value(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: _redact_value(v) for key, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_value(v) for v in value]
    return value


class SuggestionLog:
    """Append-only JSONL log of copilot activity.

    ``path=None`` keeps entries in memory (tests). Strings are redacted
    before they are stored or written, so a credential the model echoed
    back cannot land on disk.
    """

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = Path(path) if path is not None else None
        self.entries: list[dict[str, Any]] = []
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: str, **data: Any) -> dict[str, Any]:
        entry = {"event": event, **_redact_value(data)}
        self.entries.append(entry)
        if self.path is not None:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry


class SessionCopilot:
    """Watch one window on an interval and log next-best-action proposals.

    Parameters
    ----------
    settings:
        Target and interval settings.
    propose:
        ``snapshot -> ProposalBatch | list[ActionProposal] | str``. Typically
        wraps an Ultron engine.
    windows / capture / execute / kanban_check:
        Injectable platform hooks (defaults are the Windows implementations).
    gate:
        Approval gate; defaults to deny-all.
    mcp_bridge:
        Optional :class:`~ultron.session_copilot.mcp_bridge.SessionMCPBridge`
        used for ``kind="mcp"`` actions.
    log:
        Where outcomes are recorded.
    now / wait:
        Clock and sleep hooks for tests. ``wait`` defaults to the stop
        event's interruptible ``wait``.
    """

    def __init__(
        self,
        settings: CopilotSettings,
        *,
        propose: ProposeFn,
        windows: WindowsFn = enumerate_windows,
        capture: Optional[CaptureFn] = None,
        gate: Optional[ApprovalGate] = None,
        execute: ExecuteFn = execute_action,
        kanban_check: KanbanFn = check_kanban,
        mcp_bridge: Any = None,
        log: Optional[SuggestionLog] = None,
        now: Optional[NowFn] = None,
        wait: Optional[WaitFn] = None,
        screenshot_dir: Optional[Path] = None,
    ) -> None:
        self.settings = settings
        self._propose = propose
        self._windows = windows
        self._capture = capture or (
            lambda window: capture_window(window, screenshot_dir=screenshot_dir)
        )
        self._gate = gate or ApprovalGate()
        self._execute = execute
        self._kanban_check = kanban_check
        self._bridge = mcp_bridge
        self._log = log or SuggestionLog()
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._stop = threading.Event()
        self._wait: WaitFn = wait or self._stop.wait
        self.last: Optional[TickResult] = None

    # -- lifecycle ---------------------------------------------------------

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def stop(self) -> None:
        """Ask the loop to finish; safe from any thread."""
        self._stop.set()

    def run(self, max_ticks: Optional[int] = None) -> int:
        """Tick until stopped (or *max_ticks*), returning the tick count."""
        ticks = 0
        while not self._stop.is_set():
            self.tick()
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                break
            if self._stop.is_set():
                break
            self._wait(self.settings.interval_seconds)
        return ticks

    # -- one iteration -----------------------------------------------------

    def _timestamp(self) -> str:
        return self._now().isoformat(timespec="seconds")

    def _coerce_batch(self, proposed: Any) -> ProposalBatch:
        if proposed is None:
            return ProposalBatch()
        if isinstance(proposed, ProposalBatch):
            return proposed
        if isinstance(proposed, str):
            return parse_proposals(proposed)
        if isinstance(proposed, list):
            actions = [p for p in proposed if isinstance(p, ActionProposal)]
            return ProposalBatch(
                suggestions=[p.summary() for p in actions], actions=actions
            )
        raise TypeError(f"propose returned {type(proposed).__name__}")

    def _run_mcp(self, proposal: ActionProposal) -> str:
        if self._bridge is None:
            raise RuntimeError("no MCP server attached")
        tool = str(proposal.payload.get("tool", ""))
        if not tool:
            raise ValueError("MCP action has no tool name")
        arguments = proposal.payload.get("arguments") or {}
        self._bridge.call_tool(tool, arguments)
        return f"called MCP tool {tool}"

    def tick(self) -> TickResult:
        """One capture/propose/approve/log cycle. Never raises."""
        ts = self._timestamp()
        target = select_target(
            self._windows(),
            title=self.settings.target_title,
            process=self.settings.target_process,
        )
        if target is None:
            self._log.write(
                "no_target",
                timestamp=ts,
                title=self.settings.target_title,
                process=self.settings.target_process,
            )
            result = TickResult("no_target")
            self.last = result
            return result

        snapshot = self._capture(target)
        if snapshot.error and not snapshot.text:
            self._log.write(
                "capture_failed",
                timestamp=ts,
                window=target.title,
                error=snapshot.error,
            )
            result = TickResult("capture_failed", window=target, error=snapshot.error)
            self.last = result
            return result

        try:
            batch = self._coerce_batch(self._propose(snapshot))
        except Exception as exc:
            self._log.write(
                "propose_failed",
                timestamp=ts,
                window=target.title,
                error=f"{type(exc).__name__}: {exc}",
            )
            result = TickResult(
                "error", window=target, error=f"{type(exc).__name__}: {exc}"
            )
            self.last = result
            return result

        executed: list[str] = []
        denied: list[str] = []
        for action in batch.actions:
            decision = self._gate.review(action)
            if not decision.approved:
                denied.append(f"{action.summary()} [{decision.reason}]")
                self._log.write(
                    "action_denied",
                    timestamp=ts,
                    action=action.kind,
                    summary=action.summary(),
                    reason=decision.reason,
                )
                continue
            try:
                if action.kind == "mcp":
                    note = self._run_mcp(action)
                else:
                    note = self._execute(action, target)
                executed.append(f"{action.summary()} -> {note}")
                self._log.write(
                    "action_executed",
                    timestamp=ts,
                    action=action.kind,
                    summary=action.summary(),
                    result=note,
                )
            except Exception as exc:
                denied.append(f"{action.summary()} [failed: {type(exc).__name__}]")
                self._log.write(
                    "action_failed",
                    timestamp=ts,
                    action=action.kind,
                    summary=action.summary(),
                    error=f"{type(exc).__name__}: {exc}",
                )

        kanban: Optional[KanbanReport] = None
        if not batch.actions:
            try:
                kanban = self._kanban_check(self.settings.kanban_command)
            except Exception as exc:  # a broken board must not kill the loop
                kanban = KanbanReport(
                    available=False, error=f"{type(exc).__name__}: {exc}"
                )
            self._log.write(
                "kanban_checked",
                timestamp=ts,
                available=kanban.available,
                pending=list(kanban.pending),
                error=kanban.error,
            )

        self._log.write(
            "suggestion",
            timestamp=ts,
            window=target.title,
            process=target.process,
            suggestions=list(batch.suggestions),
            executed=executed,
            denied=denied,
        )
        status = "suggested" if batch.suggestions or executed else "idle"
        result = TickResult(
            status,
            window=target,
            suggestions=tuple(batch.suggestions),
            executed=tuple(executed),
            denied=tuple(denied),
            kanban=kanban,
        )
        self.last = result
        return result


__all__ = [
    "CopilotSettings",
    "ProposalBatch",
    "SessionCopilot",
    "SuggestionLog",
    "TickResult",
    "parse_proposals",
]

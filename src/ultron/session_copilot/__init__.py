"""Console session copilot: watch a target window and propose next actions.

The copilot targets a visible top-level window (for example a RustDesk or
TeamViewer window showing a shell session), captures it on an interval, asks a
model for the next best action, and logs the suggestion. It is propose-only by
default: nothing is typed or clicked into the session without explicit
per-action approval, and password/key material is never sent.

Public pieces:

- :mod:`ultron.session_copilot.window_target` -- enumerate and filter windows.
- :mod:`ultron.session_copilot.approval` -- action proposals and approval gate.
- :mod:`ultron.session_copilot.kanban` -- check a kanban board when idle.
- :mod:`ultron.session_copilot.mcp_bridge` -- attach external MCP servers.
- :mod:`ultron.session_copilot.copilot` -- the interval loop and suggestion log.
- :mod:`ultron.session_copilot.capture` -- Windows capture / action execution.
"""

from __future__ import annotations

from ultron.session_copilot.approval import (
    ActionProposal,
    ApprovalDecision,
    ApprovalGate,
    is_sensitive,
    redact,
)
from ultron.session_copilot.copilot import (
    CopilotSettings,
    ProposalBatch,
    SessionCopilot,
    SuggestionLog,
    TickResult,
    parse_proposals,
)
from ultron.session_copilot.kanban import KanbanReport, check_kanban
from ultron.session_copilot.window_target import (
    WindowInfo,
    enumerate_windows,
    filter_windows,
    select_target,
)

__all__ = [
    "ActionProposal",
    "ApprovalDecision",
    "ApprovalGate",
    "CopilotSettings",
    "KanbanReport",
    "ProposalBatch",
    "SessionCopilot",
    "SuggestionLog",
    "TickResult",
    "WindowInfo",
    "check_kanban",
    "enumerate_windows",
    "filter_windows",
    "is_sensitive",
    "parse_proposals",
    "redact",
    "select_target",
]

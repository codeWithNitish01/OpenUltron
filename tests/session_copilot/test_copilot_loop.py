"""Copilot loop: interval/stop logic with a fake clock, approval gating, logging."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ultron.session_copilot import (
    ActionProposal,
    ApprovalGate,
    CopilotSettings,
    ProposalBatch,
    SessionCopilot,
    SuggestionLog,
    parse_proposals,
)
from ultron.session_copilot.capture import SessionSnapshot
from ultron.session_copilot.kanban import KanbanReport
from ultron.session_copilot.window_target import WindowInfo

WINDOW = WindowInfo(7, "RustDesk - shell", "RustDesk.exe")


class FakeClock:
    """A clock that only moves when the copilot waits."""

    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
        self.waits: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    def wait(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.now += timedelta(seconds=seconds)


def _snapshot(window=WINDOW, text="user@host$ ", error=""):
    return SessionSnapshot(
        window=window, text=text, captured_at="2026-01-01T12:00:00+00:00", error=error
    )


def make_copilot(
    *,
    settings=None,
    propose=None,
    gate=None,
    capture=None,
    execute=None,
    kanban_check=None,
    log=None,
    clock=None,
    wait=None,
    windows=None,
    mcp_bridge=None,
):
    clock = clock or FakeClock()
    copilot = SessionCopilot(
        settings or CopilotSettings(target_title="RustDesk", interval_minutes=60),
        propose=propose or (lambda _s: ProposalBatch(suggestions=["run the tests"])),
        windows=windows or (lambda: [WINDOW]),
        capture=capture or (lambda w: _snapshot(w)),
        gate=gate,
        execute=execute or (lambda _p, _w: "done"),
        kanban_check=kanban_check
        or (lambda _cmd="": KanbanReport(available=True, pending=("Home-1 fix x",))),
        log=log,
        now=clock,
        wait=wait or clock.wait,
        mcp_bridge=mcp_bridge,
    )
    return copilot, clock


class TestIntervalAndStop:
    def test_waits_interval_between_ticks(self):
        copilot, clock = make_copilot()
        assert copilot.run(max_ticks=3) == 3
        assert clock.waits == [3600.0, 3600.0]  # no wait after the last tick

    def test_interval_is_configurable(self):
        copilot, clock = make_copilot(
            settings=CopilotSettings(target_title="RustDesk", interval_minutes=5)
        )
        copilot.run(max_ticks=2)
        assert clock.waits == [300.0]

    def test_zero_interval_is_clamped(self):
        settings = CopilotSettings(interval_minutes=0)
        assert settings.interval_seconds == 1.0

    def test_stop_before_start_ticks_nothing(self):
        copilot, clock = make_copilot()
        copilot.stop()
        assert copilot.stopped is True
        assert copilot.run() == 0
        assert clock.waits == []

    def test_stop_during_tick_skips_the_wait(self):
        holder = {}

        def propose(_snapshot):
            holder["copilot"].stop()
            return ProposalBatch(suggestions=["one last idea"])

        copilot, clock = make_copilot(propose=propose)
        holder["copilot"] = copilot
        assert copilot.run() == 1
        assert clock.waits == []

    def test_stop_from_wait_ends_the_loop(self):
        copilot, clock = make_copilot()
        calls = []

        def wait(seconds):
            calls.append(seconds)
            clock.wait(seconds)
            if len(calls) == 2:
                copilot.stop()

        copilot._wait = wait
        assert copilot.run() == 2
        assert calls == [3600.0, 3600.0]


class TestTick:
    def test_no_target_skips_propose(self):
        called = []
        copilot, _ = make_copilot(
            propose=lambda _s: called.append(1),
            windows=lambda: [],
        )
        result = copilot.tick()
        assert result.status == "no_target"
        assert called == []

    def test_capture_failure_is_reported(self):
        copilot, _ = make_copilot(capture=lambda w: _snapshot(w, text="", error="gone"))
        result = copilot.tick()
        assert result.status == "capture_failed"
        assert result.error == "gone"

    def test_propose_exception_does_not_kill_loop(self):
        def boom(_snapshot):
            raise RuntimeError("model down")

        copilot, _ = make_copilot(propose=boom)
        result = copilot.tick()
        assert result.status == "error"
        assert "RuntimeError" in result.error

    def test_denied_action_is_never_executed(self):
        executed = []
        action = ActionProposal(kind="type", text="rm -rf build", description="clean")
        copilot, _ = make_copilot(
            propose=lambda _s: ProposalBatch(actions=[action]),
            gate=ApprovalGate(lambda _p: False),
            execute=lambda p, w: executed.append(p) or "ran",
        )
        result = copilot.tick()
        assert executed == []
        assert result.executed == ()
        assert len(result.denied) == 1
        assert "not approved" in result.denied[0]

    def test_approved_action_runs_once_with_target(self):
        executed = []
        action = ActionProposal(kind="type", text="pytest -q", description="test")
        copilot, _ = make_copilot(
            propose=lambda _s: ProposalBatch(actions=[action]),
            gate=ApprovalGate(lambda _p: True),
            execute=lambda p, w: executed.append((p, w)) or "ran",
        )
        result = copilot.tick()
        assert executed == [(action, WINDOW)]
        assert result.executed == ("test -> ran",)

    def test_sensitive_action_denied_even_with_yes(self):
        executed = []
        log = SuggestionLog()
        action = ActionProposal(
            kind="type", text="password=hunter2", description="log in"
        )
        copilot, _ = make_copilot(
            propose=lambda _s: ProposalBatch(actions=[action]),
            gate=ApprovalGate(lambda _p: True),
            execute=lambda p, w: executed.append(p) or "ran",
            log=log,
        )
        result = copilot.tick()
        assert executed == []
        assert "key material" in result.denied[0]
        assert "hunter2" not in repr(log.entries)

    def test_kanban_checked_only_when_no_actions(self):
        checked = []

        def board(_cmd=""):
            checked.append(1)
            return KanbanReport(available=True, pending=("Home-1 x",))

        copilot, _ = make_copilot(kanban_check=board)
        assert copilot.tick().kanban is not None
        assert len(checked) == 1

        action = ActionProposal(kind="type", text="ls", description="list")
        copilot, _ = make_copilot(
            propose=lambda _s: ProposalBatch(actions=[action]),
            gate=ApprovalGate(lambda _p: False),
            kanban_check=board,
        )
        assert copilot.tick().kanban is None
        assert len(checked) == 1

    def test_broken_kanban_does_not_raise(self):
        def board(_cmd=""):
            raise OSError("kanban missing")

        copilot, _ = make_copilot(kanban_check=board)
        result = copilot.tick()
        assert result.kanban is not None
        assert result.kanban.available is False
        assert "OSError" in result.kanban.error

    def test_suggestion_logged_with_timestamp(self):
        log = SuggestionLog()
        copilot, clock = make_copilot(log=log)
        copilot.tick()
        entry = log.entries[-1]
        assert entry["event"] == "suggestion"
        assert entry["timestamp"] == clock.now.isoformat(timespec="seconds")
        assert entry["suggestions"] == ["run the tests"]

    def test_log_redacts_secrets_from_model_text(self):
        log = SuggestionLog()
        copilot, _ = make_copilot(
            propose=lambda _s: ProposalBatch(
                suggestions=["use token: abcdef1234567890 for auth"]
            ),
            log=log,
        )
        copilot.tick()
        assert "abcdef1234567890" not in repr(log.entries)

    def test_mcp_action_goes_to_bridge(self):
        calls = []

        class Bridge:
            def call_tool(self, name, arguments):
                calls.append((name, arguments))
                return {"ok": True}

        action = ActionProposal(
            kind="mcp",
            description="list sessions",
            payload={"tool": "session.list", "arguments": {"limit": 5}},
        )
        copilot, _ = make_copilot(
            propose=lambda _s: ProposalBatch(actions=[action]),
            gate=ApprovalGate(lambda _p: True),
            mcp_bridge=Bridge(),
        )
        result = copilot.tick()
        assert calls == [("session.list", {"limit": 5})]
        assert result.executed == ("list sessions -> called MCP tool session.list",)

    def test_mcp_action_without_bridge_fails_but_logs(self):
        action = ActionProposal(kind="mcp", payload={"tool": "x"})
        copilot, _ = make_copilot(
            propose=lambda _s: ProposalBatch(actions=[action]),
            gate=ApprovalGate(lambda _p: True),
        )
        result = copilot.tick()
        assert result.executed == ()
        assert "failed" in result.denied[0]


class TestParseProposals:
    def test_json_array_with_action_and_note(self):
        batch = parse_proposals(
            '[{"kind": "type", "text": "git status", "description": "check tree"},'
            ' {"description": "look at the failing test"}]'
        )
        assert [a.kind for a in batch.actions] == ["type"]
        assert batch.actions[0].text == "git status"
        assert "check tree" in batch.suggestions
        assert "look at the failing test" in batch.suggestions

    def test_fenced_json_is_found(self):
        batch = parse_proposals(
            'Sure:\n```json\n[{"kind": "keys", "text": "ctrl+c"}]\n```'
        )
        assert batch.actions[0].kind == "keys"

    def test_dict_with_suggestions_and_actions(self):
        batch = parse_proposals(
            '{"suggestions": ["read the log"],'
            ' "actions": [{"kind": "type", "text": "tail -n 50 app.log"}]}'
        )
        assert batch.suggestions == ["read the log"]
        assert batch.actions[0].text == "tail -n 50 app.log"

    def test_payload_is_kept(self):
        batch = parse_proposals('[{"kind": "click", "payload": {"x": 10, "y": 20}}]')
        assert batch.actions[0].payload == {"x": 10, "y": 20}

    def test_unknown_kind_becomes_suggestion(self):
        batch = parse_proposals('[{"kind": "rm-rf", "description": "nuke it"}]')
        assert batch.actions == []
        assert batch.suggestions == ["nuke it"]

    def test_plain_text_is_one_suggestion(self):
        assert parse_proposals("run pytest first").suggestions == ["run pytest first"]

    def test_empty(self):
        batch = parse_proposals("")
        assert batch.suggestions == [] and batch.actions == []

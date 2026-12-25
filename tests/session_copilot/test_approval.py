"""Approval gating: nothing runs without a per-action yes, secrets never run."""

from __future__ import annotations

from ultron.session_copilot.approval import (
    ActionProposal,
    ApprovalGate,
    is_sensitive,
    redact,
)


def _type(text: str) -> ActionProposal:
    return ActionProposal(kind="type", text=text, description=f"type {text!r}")


class TestApprovalGate:
    def test_default_denies_everything(self):
        decision = ApprovalGate().review(_type("ls"))
        assert decision.approved is False
        assert decision.reason == "not approved"

    def test_approver_can_approve(self):
        seen = []
        gate = ApprovalGate(lambda p: seen.append(p) or True)
        decision = gate.review(_type("ls -la"))
        assert decision.approved is True
        assert len(seen) == 1

    def test_sensitive_text_denied_even_if_approver_says_yes(self):
        gate = ApprovalGate(lambda _p: True)
        decision = gate.review(_type("export API_KEY=sk-abcdefghijklmnopqrstuvwx"))
        assert decision.approved is False
        assert "key material" in decision.reason

    def test_sensitive_payload_key_denied(self):
        gate = ApprovalGate(lambda _p: True)
        proposal = ActionProposal(
            kind="mcp",
            description="login",
            payload={"tool": "session.login", "arguments": {"password": "hunter2"}},
        )
        assert gate.review(proposal).approved is False

    def test_private_key_block_denied(self):
        text = (
            "-----BEGIN OPENSSH PRIVATE KEY-----\n"
            "abc\n"
            "-----END OPENSSH PRIVATE KEY-----"
        )
        assert is_sensitive(text)
        assert ApprovalGate(lambda _p: True).review(_type(text)).approved is False

    def test_unknown_kind_denied(self):
        gate = ApprovalGate(lambda _p: True)
        assert gate.review(ActionProposal(kind="delete_everything")).approved is False

    def test_broken_approver_denies_instead_of_raising(self):
        def boom(_proposal):
            raise RuntimeError("ui crashed")

        decision = ApprovalGate(boom).review(_type("ls"))
        assert decision.approved is False
        assert "RuntimeError" in decision.reason

    def test_plain_command_is_not_sensitive(self):
        assert not is_sensitive("git status && pytest -q")
        assert ApprovalGate(lambda _p: True).review(_type("git status")).approved

    def test_redact_masks_secret(self):
        out = redact("token: abcdef123456 and password=hunter2")
        assert "abcdef123456" not in out
        assert "hunter2" not in out
        assert "[REDACTED]" in out

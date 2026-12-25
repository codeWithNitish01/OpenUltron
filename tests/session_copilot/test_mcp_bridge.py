"""MCP config parsing and graceful attach, with fake clients."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ultron.session_copilot.mcp_bridge import (
    MCPServerSpec,
    SessionMCPBridge,
    attach_from_config,
    parse_mcp_servers,
)


class FakeClient:
    def __init__(self, name: str, tools: list[str], fail: str = ""):
        self.name = name
        self.tools = tools
        self.fail = fail
        self.calls: list[tuple[str, dict]] = []
        self.closed = False

    def initialize(self):
        if self.fail:
            raise ConnectionError(self.fail)

    def list_tools(self):
        return [SimpleNamespace(name=t) for t in self.tools]

    def call_tool(self, name, arguments=None):
        self.calls.append((name, arguments or {}))
        return {"server": self.name, "tool": name}

    def close(self):
        self.closed = True


def _factory(clients: dict[str, FakeClient]):
    return lambda spec: clients[spec.name]


class TestParse:
    def test_single_dict(self):
        specs = parse_mcp_servers({"name": "orca", "command": "orca", "args": ["mcp"]})
        assert specs == [MCPServerSpec(name="orca", command="orca", args=("mcp",))]

    def test_inline_json_list(self):
        specs = parse_mcp_servers(
            '[{"name": "a", "url": "http://x/mcp"}, {"name": "b", "command": "b"}]'
        )
        assert [s.name for s in specs] == ["a", "b"]
        assert specs[0].url == "http://x/mcp"

    def test_include_exclude_and_token(self):
        specs = parse_mcp_servers(
            {
                "name": "s",
                "url": "http://x",
                "token": "super-secret-token",
                "include_tools": ["a"],
                "exclude_tools": ["b"],
            }
        )
        assert specs[0].include_tools == ("a",)
        assert specs[0].exclude_tools == ("b",)
        assert "super-secret-token" not in repr(specs[0])  # token never printed

    def test_empty_is_empty(self):
        assert parse_mcp_servers("") == []
        assert parse_mcp_servers(None) == []

    @pytest.mark.parametrize(
        "bad",
        [
            {"command": "x"},  # no name
            {"name": "x"},  # no url/command
            {"name": "x", "command": "x", "args": "not-a-list"},
        ],
    )
    def test_malformed_entry_raises(self, bad):
        with pytest.raises(ValueError):
            parse_mcp_servers(bad)


class TestAttach:
    def _bridge(self, specs, clients):
        return SessionMCPBridge(specs, client_factory=_factory(clients))

    def test_discovers_tools_at_runtime(self):
        specs = [MCPServerSpec(name="orca", command="orca", args=("mcp",))]
        bridge = self._bridge(
            specs, {"orca": FakeClient("orca", ["session.list", "session.send"])}
        )
        servers = bridge.attach()
        assert servers[0].available is True
        assert servers[0].tools == ("session.list", "session.send")
        assert bridge.tool_names() == ["session.list", "session.send"]

    def test_include_exclude_filters(self):
        specs = [
            MCPServerSpec(
                name="s",
                command="s",
                include_tools=("keep",),
                exclude_tools=("keep-me-not",),
            )
        ]
        bridge = self._bridge(
            specs, {"s": FakeClient("s", ["keep", "drop", "keep-me-not"])}
        )
        assert bridge.tool_names() == ["keep"]

    def test_one_broken_server_does_not_block_others(self):
        specs = [
            MCPServerSpec(name="bad", command="bad"),
            MCPServerSpec(name="good", command="good"),
        ]
        clients = {
            "bad": FakeClient("bad", [], fail="connection refused"),
            "good": FakeClient("good", ["workspace.status"]),
        }
        bridge = self._bridge(specs, clients)
        servers = bridge.attach()
        assert [s.available for s in servers] == [False, True]
        assert "ConnectionError" in servers[0].error
        assert bridge.tool_names() == ["workspace.status"]
        assert bridge.unavailable() == [("bad", servers[0].error)]

    def test_find_tools_is_runtime_and_case_insensitive(self):
        specs = [MCPServerSpec(name="s", command="s")]
        bridge = self._bridge(
            specs, {"s": FakeClient("s", ["Session.List", "fs.read"])}
        )
        assert bridge.find_tools("session") == ["Session.List"]
        assert bridge.find_tools() == ["Session.List", "fs.read"]

    def test_call_tool_routes_to_owning_server(self):
        specs = [
            MCPServerSpec(name="a", command="a"),
            MCPServerSpec(name="b", command="b"),
        ]
        clients = {"a": FakeClient("a", ["x"]), "b": FakeClient("b", ["y"])}
        bridge = self._bridge(specs, clients)
        assert bridge.call_tool("y", {"k": 1}) == {"server": "b", "tool": "y"}
        assert clients["b"].calls == [("y", {"k": 1})]
        assert clients["a"].calls == []

    def test_call_unknown_tool_raises(self):
        bridge = self._bridge(
            [MCPServerSpec(name="a", command="a")], {"a": FakeClient("a", ["x"])}
        )
        with pytest.raises(KeyError):
            bridge.call_tool("nope")

    def test_close_closes_every_client(self):
        clients = {"a": FakeClient("a", ["x"]), "b": FakeClient("b", ["y"])}
        bridge = self._bridge(
            [
                MCPServerSpec(name="a", command="a"),
                MCPServerSpec(name="b", command="b"),
            ],
            clients,
        )
        bridge.attach()
        bridge.close()
        assert clients["a"].closed and clients["b"].closed

    def test_no_servers_degrades_to_empty(self):
        bridge = SessionMCPBridge([], client_factory=lambda _s: None)
        assert bridge.tool_names() == []
        assert bridge.unavailable() == []

    def test_attach_from_config_skips_invalid_config(self):
        bridge = attach_from_config(
            {"command": "no-name"}, client_factory=lambda _s: FakeClient("x", [])
        )
        assert bridge.servers == []

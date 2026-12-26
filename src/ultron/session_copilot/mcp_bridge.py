"""Attach external MCP servers to the session copilot (Orca and others).

The copilot can use an MCP server for session/workspace control -- listing
windows, reading a workspace, or driving a remote session -- by attaching it
here. Servers are ordinary MCP configurations, the same JSON objects accepted
by ``[tools.mcp].servers``::

    {"name": "orca", "command": "orca", "args": ["mcp"]}

or, for a running HTTP server::

    {"name": "workspace", "url": "http://127.0.0.1:8765/mcp", "token": "..."}

Adding ``orca mcp`` (or any other server) once it exists is therefore only a
config change -- no code change, no Orca-specific tool names. Tools are
discovered at runtime with ``initialize`` + ``tools/list``; a server that is
missing, refuses, or exposes nothing is reported as unavailable and skipped,
and the rest of the copilot keeps working.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

logger = logging.getLogger(__name__)

ClientFactory = Callable[["MCPServerSpec"], Any]


@dataclass(frozen=True, slots=True)
class MCPServerSpec:
    """One external MCP server configuration."""

    name: str
    url: str = ""
    command: str = ""
    args: tuple[str, ...] = ()
    token: str = field(default="", repr=False)
    include_tools: tuple[str, ...] = ()
    exclude_tools: tuple[str, ...] = ()

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> "MCPServerSpec":
        """Build a spec from a config dict.

        Raises ``ValueError`` when the entry has no name or no way to reach
        a server (neither ``url`` nor ``command``).
        """
        name = str(data.get("name", "")).strip()
        url = str(data.get("url", "") or "").strip()
        command = str(data.get("command", "") or "").strip()
        if not name:
            raise ValueError("MCP server entry needs a 'name'")
        if not url and not command:
            raise ValueError(f"MCP server {name!r} needs 'url' or 'command'")
        args = data.get("args", []) or []
        if not isinstance(args, (list, tuple)):
            raise ValueError(f"MCP server {name!r} 'args' must be a list")
        return cls(
            name=name,
            url=url,
            command=command,
            args=tuple(str(a) for a in args),
            token=str(data.get("token", "") or ""),
            include_tools=tuple(data.get("include_tools", []) or ()),
            exclude_tools=tuple(data.get("exclude_tools", []) or ()),
        )


def parse_mcp_servers(
    raw: Any,
    *,
    config_dir: Optional[Path] = None,
) -> list[MCPServerSpec]:
    """Parse inline JSON, a JSON file path, a list or a single dict.

    Resolution of file paths and relative-path safety is delegated to
    :func:`ultron.core.config.resolve_mcp_servers`, so this accepts exactly
    what the rest of Ultron accepts. Malformed entries raise ``ValueError``
    with the server name; the caller decides whether to skip or stop.
    """
    from ultron.core.config import resolve_mcp_servers

    if raw is None or raw == "":
        return []
    if isinstance(raw, dict):
        entries: list[Any] = [raw]
    elif isinstance(raw, (list, tuple)):
        entries = list(raw)
    elif isinstance(raw, str):
        from ultron.core.paths import get_config_dir

        entries = resolve_mcp_servers(raw, config_dir or get_config_dir())
    else:
        raise ValueError(f"Unsupported MCP server config type: {type(raw).__name__}")

    specs: list[MCPServerSpec] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Each MCP server entry must be an object")
        specs.append(MCPServerSpec.from_mapping(entry))
    return specs


@dataclass(slots=True)
class AttachedServer:
    """One server after an attach attempt.

    ``available`` is False when the connection, handshake or discovery
    failed; ``error`` then says why. ``tools`` are the runtime-discovered
    tool names after the server's own include/exclude filter.
    """

    spec: MCPServerSpec
    client: Any = field(default=None, repr=False)
    tools: tuple[str, ...] = ()
    error: str = ""

    @property
    def available(self) -> bool:
        return self.client is not None and not self.error


def _default_client_factory(spec: MCPServerSpec) -> Any:
    from ultron.mcp.client import MCPClient
    from ultron.mcp.transport import StdioTransport, StreamableHTTPTransport

    if spec.url:
        transport = StreamableHTTPTransport(url=spec.url, token=spec.token or None)
    else:
        transport = StdioTransport(command=[spec.command, *spec.args])
    return MCPClient(transport)


class SessionMCPBridge:
    """Attach configured MCP servers and use their tools for session control.

    Parameters
    ----------
    specs:
        Server configurations, typically from :func:`parse_mcp_servers`.
    client_factory:
        Builds a client for a spec (defaults to the stdio/HTTP MCP client).
        A client must provide ``initialize()``, ``list_tools()``,
        ``call_tool(name, arguments)`` and ``close()``.
    """

    def __init__(
        self,
        specs: Sequence[MCPServerSpec],
        *,
        client_factory: Optional[ClientFactory] = None,
    ) -> None:
        self._specs = list(specs)
        self._factory = client_factory or _default_client_factory
        self._servers: list[AttachedServer] = []
        self._attached = False

    @property
    def servers(self) -> list[AttachedServer]:
        return list(self._servers)

    def attach(self) -> list[AttachedServer]:
        """Try every server once; failures are recorded, never raised."""
        if self._attached:
            return self.servers
        self._attached = True
        for spec in self._specs:
            server = AttachedServer(spec)
            try:
                client = self._factory(spec)
                client.initialize()
                specs = client.list_tools()
                names = [t.name for t in specs]
                if spec.include_tools:
                    names = [n for n in names if n in spec.include_tools]
                if spec.exclude_tools:
                    names = [n for n in names if n not in spec.exclude_tools]
                server.client = client
                server.tools = tuple(names)
            except Exception as exc:  # one bad server must not stop the copilot
                server.error = f"{type(exc).__name__}: {exc}"
                server.client = None
                logger.info("MCP server %r unavailable: %s", spec.name, server.error)
            self._servers.append(server)
        return self.servers

    def tool_names(self) -> list[str]:
        """Every discovered tool name, across available servers."""
        if not self._attached:
            self.attach()
        return [name for server in self._servers for name in server.tools]

    def find_tools(self, *needles: str) -> list[str]:
        """Discovered tools whose name contains any needle (case-insensitive).

        Runtime discovery only -- nothing assumes an Orca-specific name.
        """
        names = self.tool_names()
        if not needles:
            return names
        wanted = [n.lower() for n in needles]
        return [name for name in names if any(w in name.lower() for w in wanted)]

    def call_tool(
        self, name: str, arguments: Optional[dict[str, Any]] = None
    ) -> dict[str, Any]:
        """Call a discovered tool on the server that exposes it.

        Raises ``KeyError`` when no attached server has the tool, and the
        server's own error propagates when the call fails.
        """
        if not self._attached:
            self.attach()
        for server in self._servers:
            if server.client is not None and name in server.tools:
                return server.client.call_tool(name, arguments or {})
        raise KeyError(f"No attached MCP server exposes tool {name!r}")

    def unavailable(self) -> list[tuple[str, str]]:
        """(server name, reason) for every server that did not attach."""
        if not self._attached:
            self.attach()
        return [(s.spec.name, s.error) for s in self._servers if not s.available]

    def close(self) -> None:
        """Close every attached client, ignoring individual failures."""
        for server in self._servers:
            if server.client is None:
                continue
            try:
                server.client.close()
            except Exception as exc:  # best effort
                logger.debug("Failed to close MCP server %r: %s", server.spec.name, exc)
            server.client = None


def attach_from_config(
    raw: Any,
    *,
    config_dir: Optional[Path] = None,
    client_factory: Optional[ClientFactory] = None,
) -> SessionMCPBridge:
    """Parse *raw* server config and attach, skipping malformed entries."""
    specs: list[MCPServerSpec] = []
    try:
        specs = parse_mcp_servers(raw, config_dir=config_dir)
    except ValueError as exc:
        logger.warning("Ignoring invalid MCP server config: %s", exc)
    bridge = SessionMCPBridge(specs, client_factory=client_factory)
    bridge.attach()
    return bridge


def iter_tool_names(servers: Iterable[AttachedServer]) -> list[str]:
    """Flat tool-name list for a set of attached servers."""
    return [name for server in servers for name in server.tools]


__all__ = [
    "AttachedServer",
    "MCPServerSpec",
    "SessionMCPBridge",
    "attach_from_config",
    "iter_tool_names",
    "parse_mcp_servers",
]

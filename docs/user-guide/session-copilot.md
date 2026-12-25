# Console Session Copilot

The session copilot watches one visible window -- a RustDesk or TeamViewer
window showing a shell, a terminal, an IDE -- and on an interval proposes the
next best action for the work in front of you. It is **propose-only by
default**: it never types or clicks into the session unless you approve that
one action, and it never sends passwords or key material.

## Point it at a window

```bash
ultron copilot windows                 # list visible top-level windows
ultron copilot windows --process RustDesk
ultron copilot target RustDesk --process RustDesk.exe --interval 60
ultron copilot show                    # saved target + interval
```

`--title` and `--process` are case-insensitive substrings; both must match
when both are given. The target is persisted in `config.toml` under
`[session_copilot]`, so it survives restarts:

```toml
[session_copilot]
target_title = "RustDesk"
target_process = "RustDesk.exe"
interval_minutes = 60
```

## Run the loop

```bash
ultron copilot run               # one check every 60 minutes, propose only
ultron copilot run --once        # a single check
ultron copilot run --interval 5  # override the saved interval
ultron copilot run --approve     # ask yes/no before each proposed action
ultron copilot run --screenshot  # save a screenshot each check
```

Every check captures the window's readable text, asks the configured Ultron
engine for the next best action, and appends the outcome to
`~/.openjarvis/session_copilot/log.jsonl` with a timestamp. Ctrl+C stops the
loop cleanly.

## Approval and safety

- No action runs without a per-action yes (`--approve`); the default gate
  denies everything.
- Password-, token- and private-key-looking text is refused even when you say
  yes, and is redacted from the log.
- A failed capture, model call, kanban check or action is logged and does not
  stop the loop.

## When there is nothing to do: kanban

If the model proposes no action, the copilot checks a kanban board: a
configured command if `[session_copilot].kanban_command` is set, otherwise
`kanban list` when the kanban CLI is on `PATH`. Pending items are printed and
logged; a machine without a board is a no-op, not an error.

## MCP integration (Orca and others)

Session/workspace control can come from any external MCP server. Configure it
exactly like other Ultron MCP servers -- inline JSON or a file path:

```toml
[session_copilot]
mcp_servers = '{"name": "orca", "command": "orca", "args": ["mcp"]}'
# or: mcp_servers = "~/.openjarvis/mcp_servers.json"
```

Orca does not reliably expose an MCP server for session control yet (there is
an upstream feature request), so the copilot discovers tools at runtime:
`initialize` then `tools/list`, whatever they are called. When the server is
absent or exposes nothing, it is reported as unavailable and the copilot keeps
working. There are no Orca-specific tool names in the code.

```bash
ultron copilot mcp --servers '{"name": "orca", "command": "orca", "args": ["mcp"]}'
ultron copilot mcp --call session.list --args '{"limit": 5}'
```

Once `orca mcp` (or any other server) is available, adding it is a config
change only.

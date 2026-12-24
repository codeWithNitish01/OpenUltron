---
name: browseros-neo
description: Drive the user's real, already-signed-in browser instead of a headless one — their tabs, sessions and logins — when a task needs a page they are logged into, a dashboard, or a local server's web UI.
metadata:
  openjarvis:
    platforms: "windows, macOS, Linux"
    prerequisites: "A browser with the BrowserOS Neo extension; reachable at its MCP endpoint."
---

# Driving the real browser

Ultron's own browser tools (`browser_navigate`, `browser_click`, `browser_type`,
`browser_screenshot`, `browser_extract`) start a headless browser with no
sessions. That is right for reading a public page and wrong for everything the
user is already signed into: their mailbox, a dashboard behind a login, a
router's admin page, a local app on `127.0.0.1`.

BrowserOS Neo is the user's own browser, driven over MCP. Use it when the page
must be one they are logged into, or when a login would otherwise be needed.

## Finding the endpoint

The Neo endpoint is a Model Context Protocol server, usually loopback-only on
the machine whose browser it drives. Ultron reaches MCP servers through its
`mcp.servers` config (a JSON list with `name` and either `url` or `command`, as
in `src/ultron/mcp/loader.py`).

1. Ask which machine the browser is on, or look for an endpoint already
   configured: `ultron doctor` reports MCP servers that fail to start.
2. If it is on another machine and the endpoint is loopback-only, do not open
   the port to the network — tunnel it instead (`ssh -N -L 9010:127.0.0.1:9010
   <host>`), then point the MCP entry at `http://127.0.0.1:9010/mcp`.
3. A Streamable-HTTP MCP endpoint wants both `Accept: application/json,
   text/event-stream`, and answers with an `Mcp-Session-Id` header the first
   call returns. Every later call in that session must send it back.

## Working with it

- **Look before acting.** Read the page (a snapshot or `read`) and act on what
  is there. A returned click is not proof: read the page again and say what
  changed.
- **Narrowest stable control.** A labelled button or a role+name beats a
  position or a long CSS path that next week's markup breaks.
- **Keep dependent steps together.** While a menu or a dialog is open, do the
  follow-up in the same call rather than coming back to a page that has moved
  on.
- **`127.0.0.1` means the machine running the browser.** Not the machine
  running Ultron. State which side a localhost address refers to, or the page
  will 404 for a reason that looks like a bug.

## When to stop and hand over

A login, a 2FA prompt, a passkey, a payment, a captcha, or anything needing a
person at that keyboard: stop, say exactly what the user should do in the
browser, and wait. Never retry a blocked page in a loop, and never type a
password that was not given for this task.

## Reporting

Say which of the two browsers you used and why, name the page you ended on, and
quote what it says rather than paraphrasing it. If the endpoint was not
reachable, report the address you tried and what it answered.

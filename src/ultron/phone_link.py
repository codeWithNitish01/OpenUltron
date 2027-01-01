"""Phone link: lets the owner's paired phone reach this Ultron from off the PC.

Ultron only answers requests addressed to this PC (localhost). A phone (the
Android app, or the web app) reaches it through Tailscale (`tailscale serve`), so
its requests name another host. Those are refused unless they carry the key from
~/.openjarvis/phone.key in the X-Ultron-Phone header. The key is made on the PC
(Settings > Phone), shown once to type into the phone, and never committed.
Unpairing deletes it, which locks every phone out at once.

Ultron's port can differ on every PC and change when another app takes it, so
Ultron points Tailscale at its own port: when you press Pair, and at each start.

The web app has to load before it can ask for the key, so its static files are
served without one. No API route is public, and a paired phone reaches only the
assistant, speech and plain chat, not the rest of the desktop API.

The same guard refuses cross-site browser requests to the API: addressed to
localhost is not proof the user asked, since any website they visit can POST
to 127.0.0.1 without a CORS preflight (and open a WebSocket, which CORS does
not cover at all). Only Ultron's own UI origins may drive the API from a
browser; requests with no Origin (curl, the apps) are unchanged.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
from typing import Any
from urllib.parse import urlsplit

from ultron.core.paths import get_config_dir

KEY = get_config_dir() / "phone.key"
HEADER = "x-ultron-phone"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}

# The web app's static files. The service worker fetches all of them without the
# key, and one refusal stops it from installing. Never add an API route here.
_SHELL_PATHS = {
    "/",
    "/index.html",
    "/ultron",
    "/ultron/",
    "/manifest.webmanifest",
    "/sw.js",
    "/registerSW.js",
    "/favicon.ico",
    "/apple-touch-icon.png",
}
_SHELL_PREFIXES = ("/assets/", "/sentinel/", "/support/", "/vision-tracker/")
_PHONE_PREFIXES = ("/v1/ultron/", "/v1/speech/")
_PHONE_PATHS = {"/v1/chat/completions"}


def paired() -> bool:
    return KEY.exists()


def pair() -> str:
    """Make the pairing key if missing (idempotent) and return it."""
    if not KEY.exists():
        KEY.parent.mkdir(parents=True, exist_ok=True)
        KEY.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    return KEY.read_text(encoding="utf-8").strip()


def unpair() -> None:
    KEY.unlink(missing_ok=True)
    port = _served_port()
    KEY.with_name("phone.port").unlink(missing_ok=True)
    try:
        handlers = _tailscale_handlers()
        if port and list(handlers) == ["/"] and _local_port(handlers) == port:
            tailscale("serve", "--https=443", "off")
    except (OSError, ValueError):
        pass  # no Tailscale: without the key the phones are locked out anyway


def tailscale(*args: str, timeout: float = 5) -> str:
    """What Tailscale's command line prints. OSError when it isn't installed."""
    exe = shutil.which("tailscale") or r"C:\Program Files\Tailscale\tailscale.exe"
    try:
        out = subprocess.run(
            [exe, *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT if args[-1] != "--json" else subprocess.DEVNULL,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except subprocess.TimeoutExpired as e:  # it waits for a click on its website
        out = e.stdout or b""
    return out.decode("utf-8", "replace")


def _tailscale_handlers() -> dict[str, Any]:
    """What this PC's https://<name>.ts.net address leads to now, by path."""
    status = json.loads(tailscale("serve", "status", "--json") or "{}") or {}
    for host, web in (status.get("Web") or {}).items():
        if host.endswith(":443"):
            return web.get("Handlers") or {}
    return {"tcp": {}} if "443" in (status.get("TCP") or {}) else {}


def _local_port(handlers: dict[str, Any]) -> int | None:
    proxy = (handlers.get("/") or {}).get("Proxy", "")
    found = re.search(r"(?:127\.0\.0\.1|localhost):(\d+)/?$", proxy)
    return int(found[1]) if found else None


def _served_port() -> int | None:
    """The port Ultron itself last gave to Tailscale."""
    try:
        return int(KEY.with_name("phone.port").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _in_use(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
        return True
    except OSError:
        return False


def serve(port: int) -> dict[str, Any]:
    """Point Tailscale at this Ultron's port. Another app's address is left alone.

    state: "ready"; "allow" (Tailscale wants a click on `url` first); "taken" (another
    app has the address); or "manual" (it failed: the user runs the command)."""
    try:
        handlers = _tailscale_handlers()
        now = _local_port(handlers)
        if now != port:
            stale = now is not None and (now == _served_port() or not _in_use(now))
            if handlers and not stale:
                return {"state": "taken"}
            said = tailscale("serve", "--bg", str(port), timeout=10)
            if _local_port(_tailscale_handlers()) != port:
                url = re.search(r"https://login\.tailscale\.com/[\w./?=&%-]+", said)
                return {"state": "allow", "url": url[0]} if url else {"state": "manual"}
        KEY.with_name("phone.port").write_text(str(port), encoding="utf-8")
        return {"state": "ready"}
    except (OSError, ValueError, AttributeError):
        return {"state": "manual"}


def follow_port(port: int) -> None:
    """At start: Ultron may have another port than when the phone was paired. A second
    Ultron leaves the address to the one that is still running."""
    before = _served_port()
    if paired() and before not in (None, port) and not _is_ultron(before):
        serve(port)


def _is_ultron(port: int) -> bool:
    import httpx

    try:
        url = f"http://127.0.0.1:{port}/v1/speech/health"
        return "available" in httpx.get(url, timeout=2).json()
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def verify(token: str | None) -> bool:
    if not token or not KEY.exists():
        return False
    return secrets.compare_digest(
        token.strip(), KEY.read_text(encoding="utf-8").strip()
    )


def host_of(header: str | None) -> str:
    """Host header without its port ("[::1]:8001" -> "[::1]")."""
    host = (header or "").lower()
    return host[: host.find("]") + 1] if host.startswith("[") else host.split(":")[0]


def is_local(headers) -> bool:  # noqa: ANN001  (any mapping with lowercase .get)
    """Addressed to this PC and not relayed. `tailscale serve` may forward with a
    local Host; its X-Forwarded-For / Tailscale-User-Login still mark it remote."""
    return (
        host_of(headers.get("host")) in LOCAL_HOSTS
        and not headers.get("x-forwarded-for")
        and not headers.get("tailscale-user-login")
    )


def phone_origin_allowed(
    origin: str | None, host: str | None, *, relayed: bool = False
) -> bool:
    """Whether *origin* is the web app this PC serves at its own ts.net address.

    `tailscale serve` may forward with a local Host; then (*relayed*) any https
    ts.net origin counts, and the caller still needs the pairing key.
    """
    try:
        url = urlsplit(origin or "")
    except ValueError:
        return False
    if url.scheme != "https" or not url.hostname:
        return False
    return url.hostname == host_of(host) or (
        relayed and url.hostname.endswith(".ts.net")
    )


def _is_shell(scope) -> bool:  # noqa: ANN001
    """A read of one of the web app's static files."""
    if scope["type"] != "http" or scope["method"] not in ("GET", "HEAD"):
        return False
    path = scope["path"]
    if ".." in path:
        return False
    return (
        path in _SHELL_PATHS
        or path.startswith(_SHELL_PREFIXES)
        or (path.startswith("/pwa-") and path.endswith(".png"))
        or (path.startswith("/workbox-") and path.endswith(".js"))
    )


def phone_route_allowed(path: str) -> bool:
    """Whether a paired phone may call this route."""
    return path in _PHONE_PATHS or path.startswith(_PHONE_PREFIXES)


def _ui_origins() -> set[str]:
    """Browser origins of Ultron's own UI (mirrors ultron_brain._check).

    The HUD moves off 5173 when another app holds it (the desktop launcher
    tries 5173-5182); a pinned ULTRON_HUD_PORT narrows it to that one port.
    Deployments with their own frontend pin it via OPENJARVIS_CORS_ORIGINS /
    ULTRON_ALLOWED_ORIGINS, the same variables CORS and _check already read.
    """
    pinned = os.environ.get("ULTRON_HUD_PORT", "")
    ports = [int(pinned)] if pinned.isdigit() else range(5173, 5183)
    origins = {
        f"http://{host}:{port}" for host in ("127.0.0.1", "localhost") for port in ports
    }
    origins |= {
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    }
    for var in ("OPENJARVIS_CORS_ORIGINS", "ULTRON_ALLOWED_ORIGINS"):
        origins |= {
            o.strip().rstrip("/")
            for o in os.environ.get(var, "").split(",")
            if o.strip() and o.strip() != "*"
        }
    return origins


def _origin_allowed(headers, allowed_origins=()) -> bool:  # noqa: ANN001
    """Whether a browser Origin is Ultron's own UI, not another website."""
    origin = (headers.get("origin") or "").strip().rstrip("/")
    if not origin:
        return True  # no Origin: not a browser request (curl, the apps, ...)
    if origin in _ui_origins() or origin in {
        o.strip().rstrip("/") for o in allowed_origins if o and o.strip() != "*"
    }:
        return True
    try:
        url = urlsplit(origin)
    except ValueError:
        return False
    # The UI this server itself serves (and the phone web app at this PC's
    # ts.net address) is same-origin: its Origin names the Host it called.
    # A DNS-rebinding page also matches its own Host, but that Host is not
    # local, so the pairing-key check below still refuses it.
    if url.scheme in ("http", "https") and "@" not in url.netloc:
        if url.netloc.lower() == (headers.get("host") or "").lower():
            return True
    # The paired phone's web app, relayed by `tailscale serve` under a local
    # Host; the pairing key is still required by the check below.
    return verify(headers.get(HEADER)) and phone_origin_allowed(
        origin,
        headers.get("host"),
        relayed=host_of(headers.get("host")) in LOCAL_HOSTS,
    )


def _cross_site_browser(scope, headers, allowed_origins=()) -> bool:  # noqa: ANN001
    """A website the user is visiting, driving this PC's API (CSRF/CSWSH).

    Only /v1/ultron/* checked Origin (ultron_brain._check); every other API
    route trusted any request addressed to localhost, and keyless local use
    is the default. A cross-site "simple" POST needs no CORS preflight, so
    any page could approve a pending action or overwrite tool credentials,
    and WebSockets have no CORS at all, so any page could also read the
    agent-event stream. Browsers always send Origin on POSTs and WebSocket
    handshakes, and Sec-Fetch-Site: cross-site on cross-site GETs (which
    carry no Origin, e.g. an <img> hitting a state-changing GET).

    Webhooks are exempt: they verify per-channel signatures and their
    senders are not browsers. The OAuth callback is a cross-site navigation
    back from the provider, so it is exempt too.
    """
    path = scope["path"]
    if not (path.startswith("/v1/") or path.startswith("/api/")):
        return False
    if path.endswith("/oauth/callback"):
        return False
    if not _origin_allowed(headers, allowed_origins):
        return True
    return (
        not headers.get("origin")
        and (headers.get("sec-fetch-site") or "").lower() == "cross-site"
    )


def guard_middleware(app, allowed_origins=()):  # noqa: ANN001, ANN201
    """ASGI guard: a request addressed to another host needs the pairing key.

    Covers every route (not only /v1/ultron), so `tailscale serve` exposes only
    the web app's static files to the tailnet without the key. CORS preflights
    never reach here: CORSMiddleware sits outside and answers them itself.
    *allowed_origins* are the deployment's configured CORS origins: a frontend
    the operator pinned there may drive the API from a browser, others may not.
    """

    async def guarded(scope, receive, send):  # noqa: ANN001
        if scope["type"] in ("http", "websocket"):
            raw = scope["headers"]
            headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in raw}
            refused = ""
            if _cross_site_browser(scope, headers, allowed_origins):
                refused = "Origin not allowed"
            elif not is_local(headers) and not _is_shell(scope):
                if not verify(headers.get(HEADER)):
                    refused = "Phone not paired"
                elif not phone_route_allowed(scope["path"]):
                    refused = "This route is not available to a paired phone"
            if refused:
                if scope["type"] == "websocket":
                    await receive()  # the connect message
                    await send({"type": "websocket.close", "code": 1008})
                    return
                from starlette.responses import JSONResponse

                await JSONResponse({"detail": refused}, status_code=403)(
                    scope, receive, send
                )
                return
        await app(scope, receive, send)

    return guarded

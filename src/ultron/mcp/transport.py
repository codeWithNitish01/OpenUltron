"""MCP transport implementations."""

from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import queue
import socket
import subprocess
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, List, Optional
from urllib.parse import urlparse

import httpx

from ultron.mcp.protocol import MCPRequest, MCPResponse

if TYPE_CHECKING:
    from ultron.mcp.server import MCPServer

logger = logging.getLogger(__name__)


class MCPTransport(ABC):
    """Abstract transport layer for MCP communication."""

    @abstractmethod
    def send(self, request: MCPRequest) -> MCPResponse:
        """Send a request and return the response."""

    def send_notification(self, request: MCPRequest) -> None:
        """Send a JSON-RPC notification (no response expected).

        The default implementation delegates to :meth:`send` and discards the
        response.  Transports may override this when the server returns no
        body for notifications (e.g. HTTP 202 Accepted).
        """
        self.send(request)

    @abstractmethod
    def close(self) -> None:
        """Release transport resources."""


class InProcessTransport(MCPTransport):
    """Direct in-process transport for testing.

    Routes requests directly to an ``MCPServer`` instance without
    serialization overhead.
    """

    def __init__(self, server: MCPServer) -> None:
        self._server = server

    def send(self, request: MCPRequest) -> MCPResponse:
        """Dispatch request directly to the server."""
        return self._server.handle(request)

    def close(self) -> None:
        """No resources to release."""


class StdioTransport(MCPTransport):
    """JSON-RPC over stdin/stdout subprocess transport.

    Launches a subprocess and communicates via JSON lines on
    stdin/stdout.
    """

    _STDOUT_QUEUE_SIZE = 1024
    _STDOUT_EOF = object()

    def __init__(
        self,
        command: List[str],
        *,
        response_timeout: float = 600.0,
    ) -> None:
        if response_timeout <= 0:
            raise ValueError("response_timeout must be positive")
        self._command = command
        self._response_timeout = response_timeout
        self._process: Optional[subprocess.Popen[str]] = None
        self._stdout_queue: queue.Queue[Any] = queue.Queue(
            maxsize=self._STDOUT_QUEUE_SIZE
        )
        self._reader_stop = threading.Event()
        self._reader_thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None
        # A single stdout stream cannot safely serve multiple independent
        # readers: one request could consume and discard another request's
        # response. Serialize complete write/read exchanges (and notification
        # writes) so response correlation remains lossless.
        self._request_lock = threading.Lock()
        self._start()

    def _start(self) -> None:
        """Start the subprocess."""
        self._process = subprocess.Popen(
            self._command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._reader_thread = threading.Thread(
            target=self._read_stdout,
            name="openjarvis-mcp-stdout",
            daemon=True,
        )
        self._reader_thread.start()
        # Nothing else reads stderr. Once the child writes more than the OS
        # pipe buffer to it, the child blocks on that write and never gets
        # to answer on stdout. Drain it continuously on a background thread.
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr,
            args=(self._process,),
            name="openjarvis-mcp-stderr",
            daemon=True,
        )
        self._stderr_thread.start()

    def _read_stdout(self) -> None:
        """Read the subprocess pipe without tying up the request thread.

        A dedicated reader is portable to Windows, where ``select`` cannot
        wait on an anonymous subprocess pipe. The bounded queue also applies
        backpressure if a server writes stdout while no request is reading.
        """
        proc = self._process
        stdout = proc.stdout if proc is not None else None
        if stdout is None:
            return

        try:
            while not self._reader_stop.is_set():
                line = stdout.readline()
                if not line:
                    break
                while not self._reader_stop.is_set():
                    try:
                        self._stdout_queue.put(line, timeout=0.1)
                        break
                    except queue.Full:
                        continue
        finally:
            while not self._reader_stop.is_set():
                try:
                    self._stdout_queue.put(self._STDOUT_EOF, timeout=0.1)
                    break
                except queue.Full:
                    continue

    def _next_stdout_line(self, deadline: float, request_id: Any) -> str:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"Timed out waiting for MCP response id {request_id!r}")
        try:
            item = self._stdout_queue.get(timeout=remaining)
        except queue.Empty as exc:
            raise RuntimeError(
                f"Timed out waiting for MCP response id {request_id!r}"
            ) from exc
        if item is self._STDOUT_EOF:
            raise RuntimeError("No response from subprocess")
        return item

    def _drain_stderr(self, proc: subprocess.Popen[str]) -> None:
        """Continuously read the child's stderr so its pipe never fills."""
        if proc.stderr is None:
            return
        for line in proc.stderr:
            line = line.rstrip("\n")
            if line:
                logger.debug("[%s stderr] %s", self._command[0], line)

    def send(self, request: MCPRequest) -> MCPResponse:
        """Write request as JSON line, read lines until the matching response.

        MCP servers may emit unsolicited notifications or stray/stale
        replies on stdout before the real response. Skip anything that
        isn't a well-formed JSON-RPC response carrying this request's id,
        rather than treating the first line as gospel (#751).
        """
        with self._request_lock:
            proc = self._process
            if proc is None or proc.stdin is None or proc.stdout is None:
                raise RuntimeError("Transport process is not running")

            line = request.to_json() + "\n"
            proc.stdin.write(line)
            proc.stdin.flush()

            deadline = time.monotonic() + self._response_timeout
            while True:
                # Check the wall-clock deadline even when a server continuously
                # floods stdout, so queued blank/noise/notification lines cannot
                # keep extending the request forever.
                response_line = self._next_stdout_line(deadline, request.id)
                response_line = response_line.strip()
                if not response_line:
                    continue

                try:
                    parsed = json.loads(response_line)
                except (json.JSONDecodeError, ValueError):
                    parsed = None

                is_response = (
                    isinstance(parsed, dict)
                    and "id" in parsed
                    and ("result" in parsed or "error" in parsed)
                    and parsed["id"] == request.id
                )
                if is_response:
                    return MCPResponse.from_json(response_line)

    def send_notification(self, request: MCPRequest) -> None:
        """Send a JSON-RPC notification — write only, never read.

        Overrides the base implementation: stdio servers do not reply
        to notifications, so the default ``send()`` would block forever
        on ``proc.stdout.readline()``.
        """
        with self._request_lock:
            proc = self._process
            if proc is None or proc.stdin is None:
                raise RuntimeError("Transport process is not running")
            line = request.to_json() + "\n"
            proc.stdin.write(line)
            proc.stdin.flush()

    def close(self) -> None:
        """Terminate the subprocess."""
        if self._process is not None:
            self._reader_stop.set()
            # Wake a request waiting on the queue before stopping the process.
            try:
                self._stdout_queue.put_nowait(self._STDOUT_EOF)
            except queue.Full:
                try:
                    self._stdout_queue.get_nowait()
                    self._stdout_queue.put_nowait(self._STDOUT_EOF)
                except (queue.Empty, queue.Full):
                    pass
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)
            if self._reader_thread is not None:
                self._reader_thread.join(timeout=1)
                self._reader_thread = None
            self._process = None
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=5)
            self._stderr_thread = None


# ---------------------------------------------------------------------------
# SSRF guard for the operator-configured MCP HTTP endpoint.
#
# The URL comes from MCP server config (a custom-tool endpoint), so
# loopback/private targets are explicitly allowed -- localhost and LAN
# servers such as Home Assistant are the documented use case. What is
# never legitimate is a cloud-metadata / link-local target, whether it
# is written literally in config or reached by DNS rebinding a public
# hostname between validation and connect. Each send therefore resolves
# once, rejects any blocked answer, and pins the TCP connection to a
# validated IP (the pattern already used by connectors/news_rss.py),
# keeping the configured hostname for the Host header and TLS SNI /
# certificate verification. Redirects are not followed, so the Bearer
# token can never be forwarded to a redirect target, and env proxies
# are disabled so a proxy cannot become the unpinned resolver.
# ---------------------------------------------------------------------------

_MAX_MCP_RESPONSE_BYTES = 10 * 1024 * 1024
_METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata.google.com"})
_METADATA_IPS = frozenset({"169.254.169.254", "100.100.100.200"})


@dataclass(frozen=True)
class _MCPEndpoint:
    scheme: str
    hostname: str
    port: int
    request_target: str
    host_header: str


def _embedded_ipv4(addr: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    """Embedded IPv4 for mapped/NAT64/6to4 forms, else None."""
    if addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    packed = addr.packed
    if packed[:12] == bytes.fromhex("0064ff9b0000000000000000"):
        return ipaddress.IPv4Address(packed[12:])
    if packed[:2] == b"\x20\x02":
        return ipaddress.IPv4Address(packed[2:6])
    return None


def _is_blocked_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(addr, ipaddress.IPv6Address):
        embedded = _embedded_ipv4(addr)
        if embedded is not None:
            addr = embedded
    return (
        str(addr) in _METADATA_IPS
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_unspecified
    )


def _literal_ip(hostname: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """IP literal for *hostname*, including disguised IPv4 forms.

    ``inet_aton`` mirrors the C resolver, which accepts decimal/hex/
    short-dotted forms (e.g. ``2852039166`` for 169.254.169.254) that
    ``ipaddress`` rejects.
    """
    try:
        return ipaddress.ip_address(hostname)
    except ValueError:
        pass
    try:
        packed = socket.inet_aton(hostname)
    except OSError:
        return None
    addr = ipaddress.IPv4Address(packed)
    return addr if str(addr) != hostname else None


def _validate_mcp_url(url: str) -> _MCPEndpoint:
    """Validate scheme/host of a configured MCP URL (no DNS here)."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("MCP server URL must be an http(s) URL")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("MCP server URL must not contain user credentials")
    hostname = parsed.hostname
    if not hostname:
        raise ValueError("MCP server URL must include a hostname")
    if hostname.lower() in _METADATA_HOSTS:
        raise ValueError(f"MCP server host is blocked (metadata): {hostname}")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("MCP server URL contains an invalid port") from exc
    literal = _literal_ip(hostname)
    if literal is not None:
        if _is_blocked_ip(literal):
            raise ValueError(
                f"MCP server address is blocked (metadata/link-local): {literal}"
            )
        connection_hostname = str(literal)
    else:
        try:
            connection_hostname = hostname.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise ValueError("MCP server hostname is not valid IDNA") from exc
    default_port = 443 if parsed.scheme == "https" else 80
    displayed = (
        f"[{connection_hostname}]"
        if ":" in connection_hostname
        else connection_hostname
    )
    host_header = displayed if port == default_port else f"{displayed}:{port}"
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"
    return _MCPEndpoint(
        scheme=parsed.scheme,
        hostname=connection_hostname,
        port=port,
        request_target=target,
        host_header=host_header,
    )


def _resolve_pinned_addresses(endpoint: _MCPEndpoint) -> tuple[str, ...]:
    """Resolve once at send time; reject if any answer is blocked."""
    literal = _literal_ip(endpoint.hostname)
    if literal is not None:
        return (str(literal),)
    try:
        results = socket.getaddrinfo(
            endpoint.hostname,
            endpoint.port,
            socket.AF_UNSPEC,
            socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise ValueError(
            f"MCP server hostname could not be resolved: {endpoint.hostname}"
        ) from exc
    addresses: list[str] = []
    for _family, _type, _proto, _canonname, sockaddr in results:
        raw_ip = sockaddr[0].split("%", 1)[0]
        try:
            address = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise ValueError(f"MCP server resolved to an invalid IP: {raw_ip}") from exc
        if _is_blocked_ip(address):
            raise ValueError(
                "MCP server hostname resolved to a blocked "
                f"(metadata/link-local) address: {address}"
            )
        if str(address) not in addresses:
            addresses.append(str(address))
    if not addresses:
        raise ValueError(
            f"MCP server hostname returned no addresses: {endpoint.hostname}"
        )
    return tuple(addresses)


class _PinnedConnectionMixin:
    """Connect to a verified IP while retaining the URL host for HTTP/TLS."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        pinned_ip: str,
        connect_timeout: float | None = None,
        **kwargs: Any,
    ) -> None:
        self._pinned_ip = pinned_ip
        self._connect_timeout = connect_timeout
        super().__init__(host, port, **kwargs)
        self._create_connection = self._create_pinned_connection

    def _create_pinned_connection(self, address, timeout, source_address):
        # Ignore address[0]: never perform a second DNS lookup. The
        # HTTPSConnection still uses self.host for SNI/cert verification.
        return socket.create_connection(
            (self._pinned_ip, address[1]),
            self._connect_timeout if self._connect_timeout is not None else timeout,
            source_address,
        )


class _PinnedHTTPConnection(_PinnedConnectionMixin, http.client.HTTPConnection):
    pass


class _PinnedHTTPSConnection(_PinnedConnectionMixin, http.client.HTTPSConnection):
    pass


class _PinnedMCPTransport(httpx.BaseTransport):
    """httpx transport that only connects to send-time-validated IPs."""

    def __init__(self, *, connect_timeout: float, request_timeout: float) -> None:
        self._connect_timeout = connect_timeout
        self._request_timeout = request_timeout

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        endpoint = _validate_mcp_url(str(request.url))
        addresses = _resolve_pinned_addresses(endpoint)
        headers = dict(request.headers)
        headers["host"] = endpoint.host_header
        # http.client does not decompress; do not invite gzip bodies
        # that would reach the JSON parser still compressed.
        headers["accept-encoding"] = "identity"
        body = request.content
        last_error: Exception | None = None
        for address in addresses:
            connection_cls = (
                _PinnedHTTPSConnection
                if endpoint.scheme == "https"
                else _PinnedHTTPConnection
            )
            connection = connection_cls(
                endpoint.hostname,
                endpoint.port,
                pinned_ip=address,
                connect_timeout=self._connect_timeout,
                timeout=self._request_timeout,
            )
            try:
                connection.request(
                    request.method,
                    endpoint.request_target,
                    body=body,
                    headers=headers,
                )
                raw = connection.getresponse()
                content = raw.read(_MAX_MCP_RESPONSE_BYTES + 1)
                if len(content) > _MAX_MCP_RESPONSE_BYTES:
                    raise ValueError(
                        f"MCP response exceeded {_MAX_MCP_RESPONSE_BYTES} bytes"
                    )
                return httpx.Response(
                    raw.status,
                    headers=raw.getheaders(),
                    content=content,
                    request=request,
                )
            except ValueError:
                raise
            except TimeoutError as exc:
                last_error = httpx.TimeoutException(str(exc), request=request)
            except (OSError, http.client.HTTPException) as exc:
                last_error = httpx.ConnectError(str(exc), request=request)
            finally:
                connection.close()
        assert last_error is not None
        raise last_error

    def close(self) -> None:
        pass


class StreamableHTTPTransport(MCPTransport):
    """MCP Streamable HTTP transport (JSON-RPC over HTTP).

    Uses a persistent ``httpx.Client`` session, tracks the
    ``Mcp-Session-Id`` header, and sends the ``Accept`` header
    required by the MCP Streamable HTTP specification.
    """

    def __init__(
        self,
        url: str,
        *,
        token: Optional[str] = None,
        connect_timeout: float = 10.0,
        request_timeout: float = 60.0,
    ) -> None:
        _validate_mcp_url(url)
        self._url = url
        self._token = token
        self._session_id: Optional[str] = None
        self._client = httpx.Client(
            transport=_PinnedMCPTransport(
                connect_timeout=connect_timeout,
                request_timeout=request_timeout,
            ),
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(
                connect=connect_timeout,
                read=request_timeout,
                write=request_timeout,
                pool=connect_timeout,
            ),
        )

    def _safe_url(self) -> str:
        """Return scheme://host:port without path or query (avoids leaking tokens)."""
        from urllib.parse import urlparse

        parsed = urlparse(self._url)
        host = parsed.hostname or ""
        if ":" in host:
            host = f"[{host}]"
        try:
            port = parsed.port
        except ValueError:
            port = None
        return f"{parsed.scheme}://{host}" + (f":{port}" if port else "")

    def _build_headers(self) -> dict:
        """Build common request headers.

        Sends ``Authorization: Bearer <token>`` when the transport was
        constructed with a token (#461) — required by authenticated MCP
        servers such as Home Assistant's. Falsy tokens (None / empty
        string) deliberately do NOT send the header, matching the
        upstream MCP spec and the cfg.get("token") plumbing in the
        builder.
        """
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if self._session_id is not None:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _post(self, request: MCPRequest) -> Any:
        """Post a request and return the raw httpx response."""
        import httpx

        headers = self._build_headers()
        try:
            response = self._client.post(
                self._url,
                json=request.to_dict(),
                headers=headers,
            )
            response.raise_for_status()
        except httpx.ConnectError as exc:
            raise RuntimeError(
                f"Failed to connect to MCP server at {self._safe_url()}: {exc}"
            ) from exc
        except httpx.TimeoutException as exc:
            raise RuntimeError(
                f"Timeout communicating with MCP server at {self._safe_url()}: {exc}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(
                f"MCP server at {self._safe_url()} returned HTTP "
                f"{exc.response.status_code}"
            ) from exc
        except ValueError as exc:
            # Send-time SSRF validation / response-size cap.
            raise RuntimeError(str(exc)) from exc

        # Track session id from the first response
        new_session_id = response.headers.get("mcp-session-id")
        if new_session_id is not None:
            self._session_id = new_session_id
        return response

    @staticmethod
    def _extract_json_from_sse(text: str) -> str:
        """Extract JSON payload from an SSE response body.

        MCP Streamable HTTP servers may respond with ``text/event-stream``
        instead of ``application/json``.  In that case the body looks like::

            event: message
            data: {"jsonrpc":"2.0", ...}

        This helper finds the last ``data:`` line and returns its content,
        which is the actual JSON-RPC response.
        """
        last_data = ""
        for line in text.splitlines():
            if line.startswith("data:"):
                last_data = line[len("data:") :].strip()
        if not last_data:
            raise RuntimeError(
                "SSE response contained no 'data:' lines"
                " — cannot extract JSON-RPC payload"
            )
        return last_data

    def send(self, request: MCPRequest) -> MCPResponse:
        """Send request via HTTP POST following the MCP Streamable HTTP spec.

        Handles both ``application/json`` and ``text/event-stream`` responses
        as allowed by the MCP Streamable HTTP specification.
        """
        response = self._post(request)
        content_type = response.headers.get("content-type", "")
        body = response.text
        if "text/event-stream" in content_type or body.lstrip().startswith("event:"):
            body = self._extract_json_from_sse(body)
        return MCPResponse.from_json(body)

    def send_notification(self, request: MCPRequest) -> None:
        """Send a notification — accept any 2xx, don't parse the body."""
        # Track session id but don't try to parse a JSON-RPC response.
        # Servers may return 202 Accepted with an empty body.
        self._post(request)

    def close(self) -> None:
        """Close the underlying httpx client."""
        self._client.close()


# Backward-compatible alias
SSETransport = StreamableHTTPTransport


__all__ = [
    "InProcessTransport",
    "MCPTransport",
    "SSETransport",
    "StdioTransport",
    "StreamableHTTPTransport",
]

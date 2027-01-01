"""SSRF hardening for the config-supplied MCP HTTP endpoint.

The MCP server URL comes from operator config (a custom-tool endpoint),
so loopback/private targets are legitimate (localhost, Home Assistant
on the LAN). Cloud-metadata / link-local targets are never legitimate,
and a public hostname must not be able to rebind to one between a
validation check and the actual connect: the transport resolves once,
rejects blocked answers, and pins the connection to a validated IP
(same pattern as ``ultron.connectors.news_rss``).
"""

from __future__ import annotations

import socket
from unittest.mock import MagicMock, patch

import httpx
import pytest

from ultron.mcp.protocol import MCPRequest
from ultron.mcp.transport import StreamableHTTPTransport


def _addrinfo(ip: str, port: int = 443):
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    sockaddr = (ip, port, 0, 0) if family == socket.AF_INET6 else (ip, port)
    return [(family, socket.SOCK_STREAM, 6, "", sockaddr)]


class TestEndpointValidation:
    @pytest.mark.parametrize(
        "url",
        [
            "http://169.254.169.254/latest/meta-data/",
            "http://169.254.170.2/v2/credentials/",
            "http://[fe80::1]/mcp",
            "http://[::ffff:169.254.169.254]/mcp",
            "http://2852039166/mcp",  # disguised 169.254.169.254
            "http://metadata.google.internal/computeMetadata/v1/",
            "http://100.100.100.200/latest/meta-data/",
            "file:///etc/passwd",
            "gopher://example.com/",
            "http://user:pass@example.com/mcp",
            "example.com/mcp",
        ],
    )
    def test_blocked_endpoints_rejected_at_construction(self, url):
        with pytest.raises(ValueError):
            StreamableHTTPTransport(url)

    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:9583/mcp",
            "http://127.0.0.1:8123/mcp",
            "http://192.168.1.50:8123/mcp",
            "https://mcp.example.com/mcp",
        ],
    )
    def test_operator_configured_private_and_public_allowed(self, url):
        transport = StreamableHTTPTransport(url)
        transport.close()


class TestSendTimePinning:
    def test_dns_answer_pointing_at_metadata_is_blocked(self):
        transport = StreamableHTTPTransport("https://mcp.example.com/mcp")
        with patch(
            "ultron.mcp.transport.socket.getaddrinfo",
            return_value=_addrinfo("169.254.169.254"),
        ):
            with pytest.raises(RuntimeError, match="blocked"):
                transport.send(MCPRequest(method="tools/list", id=1))
        transport.close()

    def test_mixed_dns_answers_with_one_blocked_are_rejected(self):
        transport = StreamableHTTPTransport("https://mcp.example.com/mcp")
        answers = _addrinfo("93.184.216.34") + _addrinfo("169.254.169.254")
        with patch("ultron.mcp.transport.socket.getaddrinfo", return_value=answers):
            with pytest.raises(RuntimeError, match="blocked"):
                transport.send(MCPRequest(method="tools/list", id=1))
        transport.close()

    def test_connection_is_pinned_to_validated_ip(self):
        """No second DNS lookup at connect time (rebinding defence)."""
        transport = StreamableHTTPTransport(
            "https://mcp.example.com/mcp", token="fake-token"
        )
        captured = {}

        class FakeConnection:
            def __init__(self, host, port, *, pinned_ip, timeout, **kwargs):
                captured.update(host=host, port=port, pinned_ip=pinned_ip)

            def request(self, method, target, body=None, headers=None):
                captured.update(method=method, target=target, headers=headers)

            def getresponse(self):
                resp = MagicMock()
                resp.status = 200
                resp.getheaders.return_value = [("content-type", "application/json")]
                resp.read.return_value = (
                    b'{"jsonrpc": "2.0", "id": 1, "result": {"tools": []}}'
                )
                return resp

            def close(self):
                pass

        with (
            patch(
                "ultron.mcp.transport.socket.getaddrinfo",
                return_value=_addrinfo("93.184.216.34"),
            ) as mock_dns,
            patch("ultron.mcp.transport._PinnedHTTPSConnection", FakeConnection),
        ):
            resp = transport.send(MCPRequest(method="tools/list", id=1))

        assert resp.result == {"tools": []}
        assert captured["pinned_ip"] == "93.184.216.34"
        # TLS SNI / Host keep the configured hostname, not the pinned IP.
        assert captured["host"] == "mcp.example.com"
        assert captured["headers"]["host"] == "mcp.example.com"
        assert captured["headers"]["authorization"] == "Bearer fake-token"
        assert captured["headers"]["accept-encoding"] == "identity"
        mock_dns.assert_called_once()
        transport.close()

    def test_oversized_response_body_is_rejected(self):
        transport = StreamableHTTPTransport("https://mcp.example.com/mcp")

        class FakeConnection:
            def __init__(self, host, port, *, pinned_ip, timeout, **kwargs):
                pass

            def request(self, method, target, body=None, headers=None):
                pass

            def getresponse(self):
                resp = MagicMock()
                resp.status = 200
                resp.getheaders.return_value = [("content-type", "application/json")]
                resp.read.side_effect = lambda n=-1: b"x" * n
                return resp

            def close(self):
                pass

        with (
            patch(
                "ultron.mcp.transport.socket.getaddrinfo",
                return_value=_addrinfo("93.184.216.34"),
            ),
            patch("ultron.mcp.transport._PinnedHTTPSConnection", FakeConnection),
        ):
            with pytest.raises(RuntimeError, match="exceeded"):
                transport.send(MCPRequest(method="tools/list", id=1))
        transport.close()


class TestRedirectAndProxyPolicy:
    def test_client_never_follows_redirects_or_uses_env_proxies(self):
        """A 3xx must not forward the Bearer token to another host, and
        an env proxy must not become the (unpinned) resolver."""
        with patch("httpx.Client") as mock_cls, patch("httpx.Timeout"):
            StreamableHTTPTransport("http://localhost:9583/mcp")
        kwargs = mock_cls.call_args[1]
        assert kwargs["follow_redirects"] is False
        assert kwargs["trust_env"] is False

    def test_redirect_response_is_an_error_not_followed(self):
        transport = StreamableHTTPTransport("https://mcp.example.com/mcp")

        class FakeConnection:
            def __init__(self, host, port, *, pinned_ip, timeout, **kwargs):
                pass

            def request(self, method, target, body=None, headers=None):
                pass

            def getresponse(self):
                resp = MagicMock()
                resp.status = 302
                resp.getheaders.return_value = [
                    ("location", "http://169.254.169.254/latest/meta-data/")
                ]
                resp.read.return_value = b""
                return resp

            def close(self):
                pass

        with (
            patch(
                "ultron.mcp.transport.socket.getaddrinfo",
                return_value=_addrinfo("93.184.216.34"),
            ),
            patch("ultron.mcp.transport._PinnedHTTPSConnection", FakeConnection),
        ):
            with pytest.raises(RuntimeError, match="302"):
                transport.send(MCPRequest(method="tools/list", id=1))
        transport.close()
        assert isinstance(httpx.HTTPStatusError, type)  # sanity: real httpx

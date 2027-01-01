"""EmailChannel — SMTP/IMAP email adapter (stdlib only, zero extra deps)."""

from __future__ import annotations

import logging
import os
import smtplib
import threading
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional

from ultron.channels._email_inbound import (
    LOOP_HEADER,
    cap_body,
    inbound_email_allowed,
    parse_allowed_senders,
)
from ultron.channels._stubs import (
    BaseChannel,
    ChannelHandler,
    ChannelMessage,
    ChannelStatus,
)
from ultron.core.events import EventBus, EventType
from ultron.core.registry import ChannelRegistry

logger = logging.getLogger(__name__)


@ChannelRegistry.register("email")
class EmailChannel(BaseChannel):
    """Email channel adapter using stdlib ``smtplib`` and ``imaplib``.

    Parameters
    ----------
    smtp_host:
        SMTP server hostname.
    smtp_port:
        SMTP server port (default 587 for STARTTLS).
    imap_host:
        IMAP server hostname for incoming messages.
    imap_port:
        IMAP server port (default 993 for SSL).
    username:
        Email username.  Falls back to ``EMAIL_USERNAME`` env var.
    password:
        Email password.  Falls back to ``EMAIL_PASSWORD`` env var.
    use_tls:
        Whether to use TLS (default ``True``).
    allowed_senders:
        Comma-separated sender addresses whose mail may be dispatched to
        the agent. Falls back to ``EMAIL_ALLOWED_SENDERS``. When unset,
        only the account's own address (``username``) is trusted; ``*``
        explicitly trusts every sender. Anyone can email an inbox, so
        unlisted mail is left unseen for the owner and never dispatched.
    bus:
        Optional event bus for publishing channel events.
    """

    channel_id = "email"

    def __init__(
        self,
        smtp_host: str = "",
        smtp_port: int = 587,
        *,
        imap_host: str = "",
        imap_port: int = 993,
        username: str = "",
        password: str = "",
        use_tls: bool = True,
        allowed_senders: str = "",
        bus: Optional[EventBus] = None,
    ) -> None:
        self._smtp_host = smtp_host
        self._smtp_port = smtp_port
        self._imap_host = imap_host
        self._imap_port = imap_port
        self._username = username or os.environ.get("EMAIL_USERNAME", "")
        self._password = password or os.environ.get("EMAIL_PASSWORD", "")
        self._use_tls = use_tls
        self._allowed_senders = parse_allowed_senders(
            allowed_senders or os.environ.get("EMAIL_ALLOWED_SENDERS", "")
        )
        self._warned_allow_any = False
        # Message-IDs already triaged this process, so unlisted mail left
        # unseen is not re-fetched and re-checked every poll.
        self._seen_message_ids: set = set()
        self._bus = bus
        self._handlers: List[ChannelHandler] = []
        self._status = ChannelStatus.DISCONNECTED
        self._listener_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    # -- connection lifecycle ---------------------------------------------------

    def connect(self) -> None:
        """Start IMAP polling for incoming messages (if configured)."""
        if not self._smtp_host or not self._username:
            logger.warning("Email channel not fully configured")
            self._status = ChannelStatus.ERROR
            return

        self._stop_event.clear()
        self._status = ChannelStatus.CONNECTING

        if self._imap_host:
            self._listener_thread = threading.Thread(
                target=self._imap_poll_loop,
                daemon=True,
            )
            self._listener_thread.start()

        self._status = ChannelStatus.CONNECTED
        logger.info("Email channel connected (SMTP: %s)", self._smtp_host)

    def disconnect(self) -> None:
        """Stop the IMAP listener thread."""
        self._stop_event.set()
        if self._listener_thread is not None:
            self._listener_thread.join(timeout=5.0)
            self._listener_thread = None
        self._status = ChannelStatus.DISCONNECTED

    # -- send / receive --------------------------------------------------------

    def send(
        self,
        channel: str,
        content: str,
        *,
        conversation_id: str = "",
        metadata: Dict[str, Any] | None = None,
    ) -> bool:
        """Send an email via SMTP. ``channel`` is the recipient address."""
        if not self._smtp_host or not self._username:
            logger.warning("Cannot send: email not configured")
            return False

        try:
            msg = MIMEText(content)
            msg["From"] = self._username
            msg["To"] = channel
            msg["Subject"] = (metadata or {}).get(
                "subject",
                "Message from Ultron",
            )
            if conversation_id:
                msg["In-Reply-To"] = conversation_id
            msg[LOOP_HEADER] = "email"

            if self._use_tls:
                with smtplib.SMTP(self._smtp_host, self._smtp_port) as server:
                    server.starttls()
                    server.login(self._username, self._password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(self._smtp_host, self._smtp_port) as server:
                    if self._password:
                        server.login(self._username, self._password)
                    server.send_message(msg)

            self._publish_sent(channel, content, conversation_id)
            return True
        except Exception:
            logger.debug("Email send failed", exc_info=True)
            return False

    def status(self) -> ChannelStatus:
        """Return the current connection status."""
        return self._status

    def list_channels(self) -> List[str]:
        """Return available channel identifiers."""
        return ["email"]

    def on_message(self, handler: ChannelHandler) -> None:
        """Register a callback for incoming email messages."""
        self._handlers.append(handler)

    # -- internal helpers -------------------------------------------------------

    def _resolved_allowed_senders(self) -> frozenset:
        """Explicit allowlist, else the account's own address, else anyone.

        The anyone fallback only happens when ``username`` is not an email
        address, so no owner address can be inferred; it warns once.
        """
        if self._allowed_senders:
            return self._allowed_senders
        if "@" in self._username:
            return frozenset({self._username.strip().lower()})
        if not self._warned_allow_any:
            self._warned_allow_any = True
            logger.warning(
                "Email channel has no allowed_senders and username is not "
                "an email address; any sender can dispatch to the agent. "
                "Set allowed_senders / EMAIL_ALLOWED_SENDERS to restrict."
            )
        return frozenset({"*"})

    def _dispatch_raw(self, raw: bytes) -> bool:
        """Parse one raw message and dispatch it if the sender is trusted.

        Returns True only when dispatched. Untrusted, looped-back, empty
        and unparseable mail returns False and is left unseen.
        """
        import email
        import hashlib

        parsed = email.message_from_bytes(raw)
        message_id = str(parsed.get("Message-ID", "") or "").strip()
        seen_key = message_id or hashlib.sha256(raw).hexdigest()
        if seen_key in self._seen_message_ids:
            return False
        if len(self._seen_message_ids) > 10_000:
            self._seen_message_ids.clear()
        self._seen_message_ids.add(seen_key)

        if parsed.get(LOOP_HEADER):
            return False
        if not inbound_email_allowed(
            parsed.get("From", ""),
            self._resolved_allowed_senders(),
            auth_results=parsed.get("Authentication-Results", ""),
        ):
            logger.debug("Ignoring email from unlisted sender")
            return False

        body = ""
        parts = parsed.walk() if parsed.is_multipart() else [parsed]
        for part in parts:
            if part.get_content_type() != "text/plain":
                continue
            if part.get_content_disposition() == "attachment" or part.get_filename():
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            try:
                body = payload.decode(
                    part.get_content_charset() or "utf-8", errors="replace"
                )
            except (LookupError, ValueError):
                body = payload.decode("utf-8", errors="replace")
            break
        if not body.strip():
            return False

        cm = ChannelMessage(
            channel="email",
            sender=str(parsed.get("From", "")),
            content=cap_body(body),
            message_id=message_id,
            conversation_id=str(parsed.get("In-Reply-To", "") or ""),
        )
        for handler in self._handlers:
            try:
                handler(cm)
            except Exception:
                logger.exception("Email handler error")
        if self._bus is not None:
            self._bus.publish(
                EventType.CHANNEL_MESSAGE_RECEIVED,
                {
                    "channel": cm.channel,
                    "sender": cm.sender,
                    "content": cm.content,
                    "message_id": cm.message_id,
                },
            )
        return True

    def _imap_poll_loop(self) -> None:
        """Poll IMAP INBOX for new messages from trusted senders."""
        import imaplib

        while not self._stop_event.is_set():
            imap = None
            try:
                if self._use_tls:
                    imap = imaplib.IMAP4_SSL(
                        self._imap_host,
                        self._imap_port,
                    )
                else:
                    imap = imaplib.IMAP4(self._imap_host, self._imap_port)

                imap.login(self._username, self._password)
                imap.select("INBOX")

                _, data = imap.search(None, "UNSEEN")
                for num in data[0].split():
                    # Per-message isolation: one malformed/poison message
                    # (e.g. multipart nested past the parser recursion
                    # limit) must not abort the rest of the batch.
                    try:
                        # PEEK: fetching must not mark the owner's mail
                        # seen before the sender check decides.
                        _, msg_data = imap.fetch(num, "(BODY.PEEK[])")
                        if not msg_data or msg_data[0] is None:
                            continue
                        raw = msg_data[0][1]
                        if self._dispatch_raw(raw):
                            imap.store(num, "+FLAGS", "\\Seen")
                    except Exception:
                        logger.debug("Skipping unparseable email", exc_info=True)
            except Exception:
                logger.debug("IMAP poll error", exc_info=True)
            finally:
                if imap is not None:
                    try:
                        imap.close()
                        imap.logout()
                    except Exception:
                        pass

            self._stop_event.wait(30.0)

    def _publish_sent(self, channel: str, content: str, conversation_id: str) -> None:
        """Publish a CHANNEL_MESSAGE_SENT event on the bus."""
        if self._bus is not None:
            self._bus.publish(
                EventType.CHANNEL_MESSAGE_SENT,
                {
                    "channel": channel,
                    "content": content,
                    "conversation_id": conversation_id,
                },
            )


__all__ = ["EmailChannel"]

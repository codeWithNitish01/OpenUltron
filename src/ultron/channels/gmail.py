"""GmailChannel — native Gmail API adapter using OAuth2."""

from __future__ import annotations

import base64
import logging
import os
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


@ChannelRegistry.register("gmail")
class GmailChannel(BaseChannel):
    """Native Gmail channel adapter using the Gmail API with OAuth2.

    Parameters
    ----------
    credentials_path:
        Path to the OAuth2 ``credentials.json`` file.
        Falls back to ``GMAIL_CREDENTIALS_PATH`` env var.
    token_path:
        Path to the stored OAuth2 token file.
        Falls back to ``GMAIL_TOKEN_PATH`` env var.
    user_id:
        Gmail user ID (default ``"me"`` for the authenticated user).
    poll_interval:
        Seconds between inbox polls (default 30).
    allowed_senders:
        Comma-separated sender addresses whose mail may be dispatched to
        the agent. Falls back to ``GMAIL_ALLOWED_SENDERS``. When unset,
        only the account's own address is trusted; ``*`` explicitly
        trusts every sender. Anyone can email an inbox, so unlisted mail
        is left unread for the owner and never dispatched.
    bus:
        Optional event bus for publishing channel events.
    """

    channel_id = "gmail"

    def __init__(
        self,
        credentials_path: str = "",
        *,
        token_path: str = "",
        user_id: str = "me",
        poll_interval: int = 30,
        allowed_senders: str = "",
        bus: Optional[EventBus] = None,
    ) -> None:
        self._credentials_path = credentials_path or os.environ.get(
            "GMAIL_CREDENTIALS_PATH",
            "",
        )
        self._token_path = token_path or os.environ.get(
            "GMAIL_TOKEN_PATH",
            "",
        )
        self._user_id = user_id
        self._poll_interval = poll_interval
        self._allowed_senders = parse_allowed_senders(
            allowed_senders or os.environ.get("GMAIL_ALLOWED_SENDERS", "")
        )
        self._own_address = user_id.strip().lower() if "@" in user_id else ""
        self._warned_allow_any = False
        # Message IDs already triaged this process, so unlisted mail left
        # unread is not re-fetched and re-checked every poll.
        self._seen_message_ids: set = set()
        self._bus = bus
        self._handlers: List[ChannelHandler] = []
        self._status = ChannelStatus.DISCONNECTED
        self._service: Any = None
        self._listener_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    # -- connection lifecycle ---------------------------------------------------

    def connect(self) -> None:
        """Load OAuth2 credentials and build the Gmail API service."""
        if not self._credentials_path and not self._token_path:
            logger.warning("No Gmail credentials configured")
            self._status = ChannelStatus.ERROR
            return

        self._stop_event.clear()
        self._status = ChannelStatus.CONNECTING

        try:
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build

            SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]

            creds: Any = None
            if self._token_path and os.path.exists(self._token_path):
                creds = Credentials.from_authorized_user_file(
                    self._token_path,
                    SCOPES,
                )

            if not creds or not creds.valid:
                if creds and creds.expired and creds.refresh_token:
                    from google.auth.transport.requests import Request

                    creds.refresh(Request())
                elif self._credentials_path and os.path.exists(
                    self._credentials_path,
                ):
                    flow = InstalledAppFlow.from_client_secrets_file(
                        self._credentials_path,
                        SCOPES,
                    )
                    creds = flow.run_local_server(port=0)
                else:
                    logger.warning("Gmail credentials not found or invalid")
                    self._status = ChannelStatus.ERROR
                    return

                # Save token for future use
                if self._token_path and creds:
                    with open(self._token_path, "w") as token_file:
                        token_file.write(creds.to_json())

            self._service = build("gmail", "v1", credentials=creds)
            self._status = ChannelStatus.CONNECTED
            logger.info("Gmail channel connected")

            # Start polling thread
            self._listener_thread = threading.Thread(
                target=self._poll_loop,
                daemon=True,
            )
            self._listener_thread.start()
        except ImportError:
            logger.warning(
                "Google API libraries not installed; "
                "install with: pip install openjarvis[channel-gmail]",
            )
            self._status = ChannelStatus.ERROR
        except Exception:
            logger.debug("Gmail connect failed", exc_info=True)
            self._status = ChannelStatus.ERROR

    def disconnect(self) -> None:
        """Stop the polling thread and clear the service."""
        self._stop_event.set()
        if self._listener_thread is not None:
            self._listener_thread.join(timeout=5.0)
            self._listener_thread = None
        self._service = None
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
        """Send an email via the Gmail API.

        ``channel`` is the recipient email address.
        """
        if self._service is None:
            logger.warning("Cannot send: Gmail service not connected")
            return False

        try:
            msg = MIMEText(content)
            msg["To"] = channel
            msg["From"] = self._user_id
            msg["Subject"] = (metadata or {}).get(
                "subject",
                "Message from Ultron",
            )
            msg[LOOP_HEADER] = "gmail"

            raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
            body: Dict[str, Any] = {"raw": raw}
            if conversation_id:
                body["threadId"] = conversation_id

            self._service.users().messages().send(
                userId=self._user_id,
                body=body,
            ).execute()

            self._publish_sent(channel, content, conversation_id)
            return True
        except Exception:
            logger.debug("Gmail send failed", exc_info=True)
            return False

    def status(self) -> ChannelStatus:
        """Return the current connection status."""
        if self._status == ChannelStatus.CONNECTED and self._service is None:
            return ChannelStatus.ERROR
        return self._status

    def list_channels(self) -> List[str]:
        """Return available channel identifiers."""
        return ["inbox"]

    def on_message(self, handler: ChannelHandler) -> None:
        """Register a callback for incoming Gmail messages."""
        self._handlers.append(handler)

    # -- internal helpers -------------------------------------------------------

    def _resolved_allowed_senders(self) -> frozenset:
        """Explicit allowlist, else the account's own address, else anyone.

        The own address comes from ``user_id`` when it is an address, else
        from the Gmail profile. The anyone fallback (profile lookup
        failed) warns once instead of silently staying open.
        """
        if self._allowed_senders:
            return self._allowed_senders
        if not self._own_address and self._service is not None:
            try:
                profile = (
                    self._service.users().getProfile(userId=self._user_id).execute()
                )
                address = profile.get("emailAddress", "")
                if isinstance(address, str) and "@" in address:
                    self._own_address = address.strip().lower()
            except Exception:
                logger.debug("Gmail profile lookup failed", exc_info=True)
        if self._own_address:
            return frozenset({self._own_address})
        if not self._warned_allow_any:
            self._warned_allow_any = True
            logger.warning(
                "Gmail channel has no allowed_senders and the account "
                "address could not be resolved; any sender can dispatch "
                "to the agent. Set allowed_senders / "
                "GMAIL_ALLOWED_SENDERS to restrict."
            )
        return frozenset({"*"})

    @staticmethod
    def _extract_body(payload: Dict[str, Any]) -> str:
        """First non-attachment text/plain body, depth/part-count capped.

        Iterative walk: a sender can nest multipart parts arbitrarily
        deep, and recursion on that shape is a stack-exhaustion crash.
        """
        stack = [(payload, 0)]
        visited = 0
        while stack and visited < 200:
            part, depth = stack.pop()
            visited += 1
            if not isinstance(part, dict) or depth > 10:
                continue
            if part.get("mimeType") == "text/plain" and not part.get("filename"):
                data = part.get("body", {}).get("data", "")
                if data:
                    try:
                        return base64.urlsafe_b64decode(data).decode(
                            "utf-8", errors="replace"
                        )
                    except Exception:
                        return ""
            # Reverse so parts are visited in document order.
            for child in reversed(part.get("parts") or []):
                stack.append((child, depth + 1))
        return ""

    def _dispatch_message(self, msg: Dict[str, Any]) -> bool:
        """Dispatch one Gmail message dict if the sender is trusted."""
        payload = msg.get("payload", {})
        headers = {
            h.get("name", "").lower(): h.get("value", "")
            for h in payload.get("headers", [])
            if isinstance(h, dict)
        }
        if headers.get(LOOP_HEADER.lower()):
            return False
        if not inbound_email_allowed(
            headers.get("from", ""),
            self._resolved_allowed_senders(),
            auth_results=headers.get("authentication-results", ""),
        ):
            logger.debug("Ignoring Gmail message from unlisted sender")
            return False
        body = self._extract_body(payload)
        if not body.strip():
            return False
        cm = ChannelMessage(
            channel="gmail",
            sender=headers.get("from", ""),
            content=cap_body(body),
            message_id=msg.get("id", ""),
            conversation_id=msg.get("threadId", ""),
        )
        for handler in self._handlers:
            try:
                handler(cm)
            except Exception:
                logger.exception("Gmail handler error")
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

    def _poll_loop(self) -> None:
        """Poll Gmail inbox for unread messages from trusted senders."""
        while not self._stop_event.is_set():
            try:
                if self._service is None:
                    break

                results = (
                    self._service.users()
                    .messages()
                    .list(userId=self._user_id, q="is:unread")
                    .execute()
                )
                messages = results.get("messages", [])

                for msg_ref in messages:
                    msg_id = msg_ref["id"]
                    if msg_id in self._seen_message_ids:
                        continue
                    if len(self._seen_message_ids) > 10_000:
                        self._seen_message_ids.clear()
                    self._seen_message_ids.add(msg_id)
                    # Per-message isolation: one malformed message must
                    # not block the rest of the inbox on every poll.
                    try:
                        msg = (
                            self._service.users()
                            .messages()
                            .get(userId=self._user_id, id=msg_id, format="full")
                            .execute()
                        )
                        if self._dispatch_message(msg):
                            # Only dispatched mail is marked read; unlisted
                            # mail stays unread for the owner.
                            self._service.users().messages().modify(
                                userId=self._user_id,
                                id=msg_id,
                                body={"removeLabelIds": ["UNREAD"]},
                            ).execute()
                    except Exception:
                        logger.debug("Skipping Gmail message", exc_info=True)

            except Exception:
                logger.debug("Gmail poll error", exc_info=True)

            self._stop_event.wait(self._poll_interval)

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


__all__ = ["GmailChannel"]

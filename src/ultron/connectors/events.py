"""Local events connector — opt-in event listings from pluggable providers.

This connector is **opt-in**: it is disabled by default, is not part of the
default morning digest, and only runs after a user enables it and sets an
explicit city. It never uses automatic geolocation: the city is a setting the
user types.

Providers (each is a separate function, easy to mock or replace):

- ``ticketmaster``      Ticketmaster Discovery API (user's own API key)
- ``eventbrite``        Eventbrite API (user's own API key)
- ``seatgeek``          SeatGeek API (user's own API key)
- ``findtorontoevents`` findtorontoevents.ca

About findtorontoevents.ca: that site is the maintainer's own Toronto events
site. It is queried with a single unauthenticated HTTP GET of its public
homepage (no login, no cookies, no API key, no identifying data beyond a normal
User-Agent); the returned HTML is parsed for event links and their titles. It
only makes sense for Toronto, so it returns nothing when the configured city is
not Toronto. If you would rather use a commercial or free alternative, use the
Ticketmaster, Eventbrite or SeatGeek providers instead (or none at all).

Config lives at ``~/.openjarvis/connectors/events.json``::

    {
      "enabled": true,
      "city": "Toronto, ON",
      "providers": {
        "ticketmaster": {"api_key": "..."},
        "seatgeek": {"api_key": "..."},
        "findtorontoevents": {"enabled": true}
      },
      "cache_ttl_minutes": 60
    }

API keys are read from that file only. They are never written to the cache,
never included in documents, and never interpolated into error messages.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional
from urllib.parse import urljoin, urlsplit

import httpx

from ultron.connectors._stubs import BaseConnector, Document, SyncStatus
from ultron.core.paths import get_config_dir
from ultron.core.registry import ConnectorRegistry

_TICKETMASTER_URL = "https://app.ticketmaster.com/discovery/v2/events.json"
_EVENTBRITE_URL = "https://www.eventbriteapi.com/v3/events/search/"
_SEATGEEK_URL = "https://api.seatgeek.com/2/events"
# The maintainer's own Toronto events site. Only its public pages are read.
_FINDTORONTOEVENTS_URL = "https://findtorontoevents.ca/"

_PROVIDER_NAMES = {
    "ticketmaster": "Ticketmaster",
    "eventbrite": "Eventbrite",
    "seatgeek": "SeatGeek",
    "findtorontoevents": "findtorontoevents.ca",
}
_API_KEY_PROVIDERS = ("ticketmaster", "eventbrite", "seatgeek")

_DEFAULT_CACHE_TTL_MINUTES = 60
_MAX_EVENTS_PER_PROVIDER = 15


class _EventsRequestLogFilter(logging.Filter):
    """Keep provider query credentials out of HTTPX request logs."""

    _CREDENTIAL_PARAMS = ("apikey", "client_id", "token", "api_key", "key")

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                self._redact(arg) if isinstance(arg, httpx.URL) else arg
                for arg in record.args
            )
        return True

    def _redact(self, url: httpx.URL) -> httpx.URL:
        if url.host not in (
            "app.ticketmaster.com",
            "www.eventbriteapi.com",
            "api.seatgeek.com",
        ):
            return url
        for param in self._CREDENTIAL_PARAMS:
            if param in url.params:
                url = url.copy_set_param(param, "[REDACTED]")
        return url


# HTTPX logs successful requests at INFO, including the URL query. Sanitize
# only this connector's credential parameters; preserve other request logging.
# Connector discovery can reload this module, so install the filter only once.
_httpx_logger = logging.getLogger("httpx")
_filter_name = "ultron.events.credentials"
if not any(getattr(f, "name", None) == _filter_name for f in _httpx_logger.filters):
    _httpx_logger.addFilter(_EventsRequestLogFilter(_filter_name))


class EventsAPIError(RuntimeError):
    """A credential-safe error returned by an events provider."""


def _redact(text: str, secrets: Iterable[str]) -> str:
    """Remove secret values from text before it is logged or stored."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[REDACTED]")
    return text


def _events_get(
    url: str,
    *,
    provider: str,
    params: Optional[Dict[str, str]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Call a provider endpoint without leaking query credentials."""
    try:
        resp = httpx.get(url, params=params or {}, headers=headers or {}, timeout=30.0)
        resp.raise_for_status()
        payload = resp.json()
    except httpx.HTTPStatusError as exc:
        # The exception string contains the full request URL, including keys.
        # Never surface provider-controlled text: it could echo a query value.
        raise EventsAPIError(
            f"{provider} returned HTTP {exc.response.status_code}"
        ) from None
    except httpx.RequestError:
        # RequestError also formats the request URL, so do not interpolate it.
        raise EventsAPIError(f"{provider} could not be reached") from None
    except (TypeError, ValueError):
        raise EventsAPIError(f"{provider} returned an invalid JSON response") from None

    if not isinstance(payload, dict):
        raise EventsAPIError(f"{provider} returned an invalid response")
    return payload


def _events_get_text(url: str, *, provider: str) -> str:
    """Fetch a public HTML page without authentication."""
    try:
        resp = httpx.get(url, timeout=30.0, follow_redirects=True)
        resp.raise_for_status()
        return resp.text
    except httpx.HTTPStatusError as exc:
        raise EventsAPIError(
            f"{provider} returned HTTP {exc.response.status_code}"
        ) from None
    except httpx.RequestError:
        raise EventsAPIError(f"{provider} could not be reached") from None


def _clean_event(
    title: Any, when: Any = "", url: Any = "", venue: Any = ""
) -> Optional[Dict[str, str]]:
    """Normalize one provider item; drop items without a usable title."""
    if not isinstance(title, str):
        return None
    title = " ".join(title.split())
    if not title:
        return None
    event = {"title": title[:200]}
    if isinstance(when, str) and when.strip():
        event["when"] = when.strip()[:80]
    if isinstance(url, str) and url.startswith(("http://", "https://")):
        event["url"] = url
    if isinstance(venue, str) and venue.strip():
        event["venue"] = venue.strip()[:120]
    return event


def fetch_ticketmaster(api_key: str, city: str) -> List[Dict[str, str]]:
    """Fetch upcoming events for *city* from the Ticketmaster Discovery API."""
    payload = _events_get(
        _TICKETMASTER_URL,
        provider="Ticketmaster",
        params={"apikey": api_key, "city": city, "size": "20", "sort": "date,asc"},
    )
    embedded = payload.get("_embedded") or {}
    raw_events = embedded.get("events") if isinstance(embedded, dict) else None
    events: List[Dict[str, str]] = []
    for item in raw_events or []:
        if not isinstance(item, dict):
            continue
        start = (item.get("dates") or {}).get("start") or {}
        when = " ".join(
            part for part in (start.get("localDate"), start.get("localTime")) if part
        )
        venues = (item.get("_embedded") or {}).get("venues") or []
        venue = ""
        if venues and isinstance(venues[0], dict):
            venue = venues[0].get("name", "")
        event = _clean_event(item.get("name"), when, item.get("url"), venue)
        if event:
            events.append(event)
    return events[:_MAX_EVENTS_PER_PROVIDER]


def fetch_eventbrite(api_key: str, city: str) -> List[Dict[str, str]]:
    """Fetch upcoming events for *city* from the Eventbrite API."""
    payload = _events_get(
        _EVENTBRITE_URL,
        provider="Eventbrite",
        params={"location.address": city, "expand": "venue"},
        # Eventbrite expects the private token as a bearer token, not a query
        # parameter, so it cannot end up in a logged URL.
        headers={"Authorization": f"Bearer {api_key}"},
    )
    events: List[Dict[str, str]] = []
    for item in payload.get("events") or []:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or {}
        start = item.get("start") or {}
        venue = (item.get("venue") or {}).get("name", "")
        event = _clean_event(
            name.get("text") if isinstance(name, dict) else name,
            start.get("local") if isinstance(start, dict) else "",
            item.get("url"),
            venue,
        )
        if event:
            events.append(event)
    return events[:_MAX_EVENTS_PER_PROVIDER]


def fetch_seatgeek(api_key: str, city: str) -> List[Dict[str, str]]:
    """Fetch upcoming events for *city* from the SeatGeek API."""
    payload = _events_get(
        _SEATGEEK_URL,
        provider="SeatGeek",
        params={"client_id": api_key, "venue.city": city, "per_page": "20"},
    )
    events: List[Dict[str, str]] = []
    for item in payload.get("events") or []:
        if not isinstance(item, dict):
            continue
        venue = (item.get("venue") or {}).get("name", "")
        event = _clean_event(
            item.get("title") or item.get("short_title"),
            item.get("datetime_local", ""),
            item.get("url"),
            venue,
        )
        if event:
            events.append(event)
    return events[:_MAX_EVENTS_PER_PROVIDER]


def _parse_event_links(html: str, base_url: str) -> List[Dict[str, str]]:
    """Extract event-looking links from a public page's HTML."""
    from lxml import html as lxml_html

    try:
        tree = lxml_html.fromstring(html)
    except (ValueError, TypeError):
        raise EventsAPIError(
            "findtorontoevents.ca returned an unreadable page"
        ) from None

    events: List[Dict[str, str]] = []
    seen: set[str] = set()
    for anchor in tree.iter("a"):
        href = (anchor.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        url = urljoin(base_url, href)
        if "event" not in urlsplit(url).path.casefold() or url in seen:
            continue
        text = " ".join((anchor.text_content() or "").split())
        if not 3 <= len(text) <= 120:
            continue
        seen.add(url)
        events.append({"title": text, "url": url})
        if len(events) >= _MAX_EVENTS_PER_PROVIDER:
            break
    return events


def fetch_findtorontoevents(city: str) -> List[Dict[str, str]]:
    """Read public event links from findtorontoevents.ca (our own site).

    This is the maintainer's Toronto events site, not a third-party service.
    Only the public homepage is requested: one unauthenticated GET, no
    cookies, login or API key, and the HTML is parsed for event links. The
    site covers Toronto, so nothing is fetched for other cities. Prefer the
    Ticketmaster/Eventbrite/SeatGeek providers if you want another source.
    """
    if "toronto" not in city.casefold():
        return []
    html = _events_get_text(_FINDTORONTOEVENTS_URL, provider="findtorontoevents.ca")
    return _parse_event_links(html, _FINDTORONTOEVENTS_URL)


def _format_events(provider: str, city: str, events: List[Dict[str, str]]) -> str:
    """Render a provider's events as a short digest block."""
    lines = [f"Events in {city} from {_PROVIDER_NAMES.get(provider, provider)}:"]
    for event in events:
        detail = event["title"]
        if event.get("when"):
            detail += f" — {event['when']}"
        if event.get("venue"):
            detail += f" @ {event['venue']}"
        if event.get("url"):
            detail += f" ({event['url']})"
        lines.append(f"- {detail}")
    return "\n".join(lines)


@ConnectorRegistry.register("events")
class EventsConnector(BaseConnector):
    """Opt-in local events listings from user-selected providers."""

    connector_id = "events"
    display_name = "Local Events"
    auth_type = "token"

    def __init__(
        self,
        *,
        token_path: str | None = None,
        cache_path: str | None = None,
    ) -> None:
        config_dir = get_config_dir() / "connectors"
        self._token_path = (
            Path(token_path) if token_path is not None else config_dir / "events.json"
        )
        self._cache_path = (
            Path(cache_path)
            if cache_path is not None
            else config_dir / "events_cache.json"
        )
        self._status = SyncStatus()
        fetcher_type = Callable[[Dict[str, Any], str], List[Dict[str, str]]]
        self._fetchers: Dict[str, fetcher_type] = {
            "ticketmaster": lambda cfg, city: fetch_ticketmaster(
                str(cfg.get("api_key", "")), city
            ),
            "eventbrite": lambda cfg, city: fetch_eventbrite(
                str(cfg.get("api_key", "")), city
            ),
            "seatgeek": lambda cfg, city: fetch_seatgeek(
                str(cfg.get("api_key", "")), city
            ),
            "findtorontoevents": lambda cfg, city: fetch_findtorontoevents(city),
        }

    # -- configuration -----------------------------------------------------

    def _load_config(self) -> Dict[str, Any]:
        """Load settings from disk; a missing file means 'not enabled'."""
        try:
            data = json.loads(self._token_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(data, dict):
            return {}
        return data

    def configure(
        self,
        *,
        city: str,
        providers: Dict[str, Dict[str, Any]],
        enabled: bool = True,
        cache_ttl_minutes: int = _DEFAULT_CACHE_TTL_MINUTES,
    ) -> None:
        """Persist the explicit city and provider keys (no network call).

        This connector installs nothing by default: call this only when the
        user asks for it. ``city`` is required and is never inferred from the
        device's location.
        """
        city = city.strip()
        if not city:
            raise ValueError("An events city is required")
        if not isinstance(providers, dict) or not providers:
            raise ValueError("At least one events provider must be configured")
        normalized: Dict[str, Dict[str, Any]] = {}
        for provider_id, provider_config in providers.items():
            if provider_id not in self._fetchers:
                raise ValueError(f"Unknown events provider: {provider_id}")
            if not isinstance(provider_config, dict):
                raise ValueError(f"Invalid config for events provider: {provider_id}")
            api_key = str(provider_config.get("api_key", "")).strip()
            if provider_id in _API_KEY_PROVIDERS and not api_key:
                raise ValueError(f"An API key is required for {provider_id}")
            normalized[provider_id] = {
                "api_key": api_key,
                "enabled": bool(provider_config.get("enabled", True)),
            }

        from ultron.security.file_utils import secure_write_json

        secure_write_json(
            self._token_path,
            {
                "enabled": bool(enabled),
                "city": city,
                "providers": normalized,
                "cache_ttl_minutes": max(1, int(cache_ttl_minutes)),
            },
        )

    def is_connected(self) -> bool:
        config = self._load_config()
        if config.get("enabled") is not True:
            return False
        if not str(config.get("city", "")).strip():
            return False
        providers = config.get("providers")
        if not isinstance(providers, dict):
            return False
        for provider_id, provider_config in providers.items():
            if provider_id not in self._fetchers:
                continue
            if not isinstance(provider_config, dict):
                continue
            if not provider_config.get("enabled", True):
                continue
            if provider_id in _API_KEY_PROVIDERS:
                if str(provider_config.get("api_key", "")).strip():
                    return True
            else:
                return True
        return False

    def disconnect(self) -> None:
        for path in (self._token_path, self._cache_path):
            if path.exists():
                path.unlink()

    # -- cache -------------------------------------------------------------

    def _load_cache(self) -> Dict[str, Any]:
        try:
            data = json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_cache(self, cache: Dict[str, Any]) -> None:
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            self._cache_path.write_text(json.dumps(cache), encoding="utf-8")
        except OSError:
            return  # a cache write failure must never break the digest

    def _fetch_with_cache(
        self,
        provider_id: str,
        city: str,
        fetcher: Callable[[], List[Dict[str, str]]],
        ttl_seconds: float,
    ) -> List[Dict[str, str]]:
        key = f"{provider_id}:{city.casefold()}"
        cache = self._load_cache()
        entry = cache.get(key)
        now = time.time()
        if isinstance(entry, dict):
            try:
                fresh = now - float(entry.get("fetched_at", 0)) < ttl_seconds
            except (TypeError, ValueError):
                fresh = False
            if fresh and isinstance(entry.get("events"), list):
                return entry["events"]
        events = fetcher()
        cache[key] = {"fetched_at": now, "events": events}
        self._save_cache(cache)
        return events

    # -- sync --------------------------------------------------------------

    def sync(
        self, *, since: Optional[datetime] = None, cursor: Optional[str] = None
    ) -> Iterator[Document]:
        """Yield one digest Document per provider; failures are best-effort.

        Nothing is yielded unless the user enabled the connector. A provider
        that fails is reported in a short status Document instead of aborting
        the whole sync.
        """
        config = self._load_config()
        if config.get("enabled") is not True:
            return
        city = str(config.get("city", "")).strip()
        providers = config.get("providers")
        if not city or not isinstance(providers, dict):
            return

        try:
            ttl_minutes = float(
                config.get("cache_ttl_minutes", _DEFAULT_CACHE_TTL_MINUTES)
            )
        except (TypeError, ValueError):
            ttl_minutes = _DEFAULT_CACHE_TTL_MINUTES
        ttl_seconds = max(1.0, ttl_minutes) * 60.0

        failures: List[str] = []
        synced = 0
        for provider_id, provider_config in providers.items():
            fetcher = self._fetchers.get(provider_id)
            if fetcher is None or not isinstance(provider_config, dict):
                continue
            if not provider_config.get("enabled", True):
                continue
            api_key = str(provider_config.get("api_key", "")).strip()
            if provider_id in _API_KEY_PROVIDERS and not api_key:
                continue
            try:
                events = self._fetch_with_cache(
                    provider_id,
                    city,
                    lambda: fetcher(provider_config, city),
                    ttl_seconds,
                )
            except EventsAPIError as exc:
                failures.append(f"{provider_id}: {_redact(str(exc), [api_key])}")
                continue
            if not events:
                continue
            synced += len(events)
            yield Document(
                doc_id=f"events-{provider_id}-{city}",
                source="events",
                doc_type="listing",
                content=_redact(_format_events(provider_id, city, events), [api_key]),
                title=(
                    f"Events in {city} — "
                    f"{_PROVIDER_NAMES.get(provider_id, provider_id)}"
                ),
                timestamp=datetime.now(),
                metadata={"provider": provider_id, "city": city, "count": len(events)},
            )

        if failures:
            yield Document(
                doc_id=f"events-status-{city}",
                source="events",
                doc_type="digest",
                content="Some event sources were unavailable: " + "; ".join(failures),
                title=f"Events status — {city}",
                timestamp=datetime.now(),
                metadata={"city": city, "failed_providers": len(failures)},
            )

        self._status.state = "idle"
        self._status.items_synced = synced
        self._status.last_sync = datetime.now()

    def sync_status(self) -> SyncStatus:
        return self._status


__all__ = [
    "EventsAPIError",
    "EventsConnector",
    "fetch_eventbrite",
    "fetch_findtorontoevents",
    "fetch_seatgeek",
    "fetch_ticketmaster",
]

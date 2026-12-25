"""Tests for EventsConnector — opt-in local events listings."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from ultron.connectors._stubs import Document
from ultron.connectors.events import (
    EventsAPIError,
    EventsConnector,
    _redact,
    fetch_findtorontoevents,
)
from ultron.core.registry import ConnectorRegistry


def _connector(tmp_path, config=None):
    config_path = tmp_path / "events.json"
    if config is not None:
        config_path.write_text(json.dumps(config), encoding="utf-8")
    return EventsConnector(
        token_path=str(config_path), cache_path=str(tmp_path / "events_cache.json")
    )


def _enabled_config(**overrides):
    config = {
        "enabled": True,
        "city": "Toronto, ON",
        "providers": {
            "ticketmaster": {"api_key": "tm-secret", "enabled": True},
            "findtorontoevents": {"enabled": True},
        },
        "cache_ttl_minutes": 60,
    }
    config.update(overrides)
    return config


def test_events_registered():
    """EventsConnector is discoverable via ConnectorRegistry."""
    from ultron.connectors.events import EventsConnector as cls

    if not ConnectorRegistry.contains("events"):
        ConnectorRegistry.register_value("events", cls)
    assert ConnectorRegistry.get("events").connector_id == "events"
    assert cls.display_name == "Local Events"
    assert cls.auth_type == "token"


def test_opt_in_disabled_by_default(tmp_path):
    """No config file means the connector is off and syncs nothing."""
    connector = _connector(tmp_path)
    assert connector.is_connected() is False
    assert list(connector.sync()) == []


def test_disabled_config_stays_off(tmp_path):
    connector = _connector(tmp_path, _enabled_config(enabled=False))
    assert connector.is_connected() is False
    with patch("ultron.connectors.events.fetch_ticketmaster") as fetch:
        assert list(connector.sync()) == []
    fetch.assert_not_called()


def test_configure_requires_explicit_city(tmp_path):
    connector = _connector(tmp_path)
    with pytest.raises(ValueError, match="city"):
        connector.configure(city="  ", providers={"findtorontoevents": {}})


def test_configure_rejects_unknown_provider(tmp_path):
    connector = _connector(tmp_path)
    with pytest.raises(ValueError, match="Unknown events provider"):
        connector.configure(city="Toronto", providers={"myspace": {}})


def test_configure_requires_api_key_for_api_provider(tmp_path):
    connector = _connector(tmp_path)
    with pytest.raises(ValueError, match="API key"):
        connector.configure(city="Toronto", providers={"ticketmaster": {}})


def test_configure_persists_city_and_enables(tmp_path):
    connector = _connector(tmp_path)
    connector.configure(
        city="Toronto, ON",
        providers={"findtorontoevents": {"enabled": True}},
    )
    saved = json.loads((tmp_path / "events.json").read_text(encoding="utf-8"))
    assert saved["enabled"] is True
    assert saved["city"] == "Toronto, ON"  # explicit setting, never geolocation
    assert connector.is_connected() is True


def test_sync_yields_one_document_per_provider(tmp_path):
    connector = _connector(tmp_path, _enabled_config())
    tm_events = [
        {"title": "Concert", "when": "2026-04-01", "url": "https://tm.example/1"}
    ]
    local_events = [{"title": "Meetup", "url": "https://findtorontoevents.ca/e/2"}]
    with (
        patch("ultron.connectors.events.fetch_ticketmaster", return_value=tm_events),
        patch(
            "ultron.connectors.events.fetch_findtorontoevents",
            return_value=local_events,
        ),
    ):
        docs = list(connector.sync())

    assert len(docs) == 2
    assert all(isinstance(doc, Document) for doc in docs)
    assert docs[0].source == "events"
    assert docs[0].doc_type == "listing"
    assert "Concert" in docs[0].content
    assert docs[0].metadata["provider"] == "ticketmaster"
    assert "Meetup" in docs[1].content


def test_sync_is_best_effort_and_redacts_keys(tmp_path):
    connector = _connector(tmp_path, _enabled_config())
    with (
        patch(
            "ultron.connectors.events.fetch_ticketmaster",
            side_effect=EventsAPIError("Ticketmaster returned HTTP 503"),
        ),
        patch("ultron.connectors.events.fetch_findtorontoevents", return_value=[]),
    ):
        docs = list(connector.sync())

    assert len(docs) == 1
    assert docs[0].doc_type == "digest"
    assert "ticketmaster" in docs[0].content
    assert "tm-secret" not in docs[0].content


def test_sync_uses_cache(tmp_path):
    connector = _connector(tmp_path, _enabled_config())
    with patch(
        "ultron.connectors.events.fetch_ticketmaster",
        return_value=[{"title": "Cached show"}],
    ) as fetch:
        list(connector.sync())
        list(connector.sync())
    assert fetch.call_count == 1


def test_findtorontoevents_skips_other_cities():
    with patch("ultron.connectors.events._events_get_text") as fetch:
        assert fetch_findtorontoevents("Vancouver, BC") == []
    fetch.assert_not_called()


def test_findtorontoevents_parses_public_page():
    html = (
        "<html><body>"
        '<a href="/events/42">Toronto Jazz Night</a>'
        '<a href="/about">About us</a>'
        "</body></html>"
    )
    with patch("ultron.connectors.events._events_get_text", return_value=html):
        events = fetch_findtorontoevents("Toronto, ON")
    assert events == [
        {"title": "Toronto Jazz Night", "url": "https://findtorontoevents.ca/events/42"}
    ]


def test_redact_removes_secret():
    assert _redact("key=abc123 failed", ["abc123"]) == "key=[REDACTED] failed"

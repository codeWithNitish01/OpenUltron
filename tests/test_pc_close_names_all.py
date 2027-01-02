"""The question before closing names every program the yes would close."""

from types import SimpleNamespace

import pytest

from ultron.server import pc_control


@pytest.fixture(autouse=True)
def running(monkeypatch):
    monkeypatch.setattr(pc_control, "_LINUX", False)
    names = ["msedge.exe", "ms-teams.exe", "msedge.exe", "Spotify.exe"]
    monkeypatch.setattr(
        pc_control.psutil,
        "process_iter",
        lambda _fields: [
            SimpleNamespace(info={"name": name, "username": "me"}) for name in names
        ],
    )


@pytest.mark.parametrize(
    "said, asked",
    [
        ("Microsoft", "msedge, ms-teams (3 processes)"),
        ("Edge", "msedge (2 processes)"),
        ("Spotify", "Spotify (1 process)"),
    ],
)
def test_every_program_is_named(said, asked):
    question = pc_control.run("close_app", {"name": said}, "")["confirm"]
    assert question.startswith(f"I'm about to close {asked}. ")


@pytest.mark.parametrize("args", [{}, {"name": ""}, {"name": " "}, {"name": ".exe"}])
def test_no_name_closes_nothing(args):
    assert "isn't running" in pc_control.run("close_app", args, "")

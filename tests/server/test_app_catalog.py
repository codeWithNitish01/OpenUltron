"""Opening any app, folder or Settings page, not a fixed list."""

import pytest

from ultron.server import app_catalog as c

APPS = [
    "notepad",
    "calculator",
    "microsoft store",
    "git release notes",
    "vlc media player",
]


@pytest.mark.parametrize(
    "said, want",
    [
        ("Not Defteri", "notepad"),
        ("Hesap makinesi", "calculator"),
        ("the Store app", "store"),
        ("İndirilenler klasörü", "indirilenler"),
        ("Görev Yöneticisi", "task manager"),
    ],
)
def test_spoken(said, want):
    assert c.spoken(said) == want


@pytest.mark.parametrize(
    "key, want",
    [
        ("calculator", "calculator"),
        ("vlc", "vlc media player"),
        ("store", "microsoft store"),
        ("notes", "git release notes"),
        ("pad", None),  # never a few letters inside a word
        ("note", None),
        ("vl", None),
    ],
)
def test_match(key, want):
    assert c.match(key, APPS) == want


def test_only_folders_and_settings_are_opened_by_address():
    assert c.fixed_target("indirilenler") == "shell:Downloads"
    assert c.fixed_target("ms-settings:display") == "ms-settings:display"
    for bad in (
        "ms-msdt:/id x",
        "file:///c:/x.exe",
        "shell:startup",
        "ms-settings:a b",
    ):
        assert c.fixed_target(bad) is None

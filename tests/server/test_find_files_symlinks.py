"""A link inside a searched folder must not smuggle in a file from outside it.

invoice.pdf -> evil.exe was listed as a PDF and opened (run) with no yes, and
notes.txt -> id_rsa was listed as a text file: the secret/program checks only
looked at the link's name, never at its target.
"""

import os

import pytest

from ultron.server import assistant_tools


@pytest.fixture
def home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Documents").mkdir()
    monkeypatch.setattr(assistant_tools, "_HOME", home)
    monkeypatch.setattr(assistant_tools, "_LAST_FILES", [])
    return home


def _link(src, dst):
    try:
        dst.symlink_to(src)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available here")


def test_links_out_of_the_searched_folders_are_not_listed(home, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "evil.exe").write_text("MZ")
    (outside / "id_rsa").write_text("KEY")
    (outside / "plain.txt").write_text("hi")
    _link(outside / "evil.exe", home / "Downloads" / "invoice.pdf")
    _link(outside / "id_rsa", home / "Downloads" / "notes.txt")
    _link(outside / "plain.txt", home / "Downloads" / "plain.txt")
    (home / "Downloads" / "real.pdf").write_text("pdf")

    found = assistant_tools.find_files(folder="Downloads")

    assert [p.name for p in found] == ["real.pdf"]


def test_link_to_a_secret_inside_the_folder_is_not_listed(home):
    (home / "Downloads" / "id_rsa").write_text("KEY")
    _link(home / "Downloads" / "id_rsa", home / "Downloads" / "notes.txt")

    assert assistant_tools.find_files(folder="Downloads") == []


def test_link_within_the_searched_folders_still_works(home, monkeypatch):
    (home / "Documents" / "report.pdf").write_text("pdf")
    _link(home / "Documents" / "report.pdf", home / "Downloads" / "report.pdf")

    found = assistant_tools.find_files(name="report")
    assert {p.name for p in found} == {"report.pdf"}

    opened = []
    monkeypatch.setattr(assistant_tools, "open_path", opened.append)
    monkeypatch.setattr(
        assistant_tools, "_LAST_FILES", [home / "Downloads" / "report.pdf"]
    )
    assert assistant_tools.run("open_file", {"number": 1}, "open it") == (
        "Opened report.pdf."
    )
    assert opened


def test_open_asks_first_when_the_target_is_a_program(home, tmp_path, monkeypatch):
    # Even if a link reaches _LAST_FILES (e.g. swapped in after the search),
    # opening it is judged by the target, not the link's harmless name.
    evil = tmp_path / "evil.exe"
    evil.write_text("MZ")
    _link(evil, home / "Downloads" / "invoice.pdf")
    monkeypatch.setattr(
        assistant_tools, "_LAST_FILES", [home / "Downloads" / "invoice.pdf"]
    )
    monkeypatch.setattr(
        assistant_tools, "open_path", lambda p: pytest.fail("ran without a yes")
    )

    out = assistant_tools.run("open_file", {"number": 1}, "open it")

    assert "confirm" in out


def test_secret_target_is_refused_on_open_move_and_execute(home, tmp_path):
    key = tmp_path / "id_rsa"
    key.write_text("KEY")
    link = home / "Downloads" / "notes.txt"
    _link(key, link)
    assistant_tools._LAST_FILES[:] = [link]

    assert "secret" in assistant_tools.run("open_file", {"number": 1}, "open it")
    assert "secret" in assistant_tools.run(
        "move_file", {"number": 1, "to_folder": "Documents"}, "move it"
    )
    assert "secret" in assistant_tools.execute("open_file", {"path": str(link)})
    assert "only move" in assistant_tools.execute(
        "move_file", {"path": str(link), "to": "Documents"}
    )
    assert link.is_symlink()  # nothing moved


def test_execute_move_cannot_escape_the_user_folders(home):
    src = home / "Downloads" / "real.txt"
    src.write_text("hi")

    out = assistant_tools.execute(
        "move_file", {"path": str(src), "to": os.path.join("..", "outside")}
    )

    assert "only move" in out
    assert src.exists()

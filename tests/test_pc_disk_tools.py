"""Read-only disk tools: folder size summary and duplicate-file report."""

import os

import pytest

from ultron.server import pc_control


@pytest.fixture(autouse=True)
def _fresh_cache():
    pc_control._USAGE_CACHE.clear()
    yield
    pc_control._USAGE_CACHE.clear()


@pytest.fixture
def no_everything(monkeypatch):
    """Deterministic walk path even on a machine with Everything installed."""
    monkeypatch.setattr(pc_control, "_everything_exe", lambda: None)


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


# -- folder sizes ---------------------------------------------------------------


def test_folder_sizes_totals_and_ranks_children(tmp_path):
    _write(tmp_path / "small" / "a.bin", b"x" * 10)
    _write(tmp_path / "big" / "b.bin", b"x" * 300)
    _write(tmp_path / "big" / "nested" / "c.bin", b"x" * 200)
    _write(tmp_path / "root.bin", b"x" * 5)

    out = pc_control.run("folder_sizes", {"path": str(tmp_path), "depth": 2}, "")

    assert out["size_bytes"] == 515
    assert out["files"] == 4
    assert [row["name"] for row in out["top"]] == ["big", "small"]
    big = out["top"][0]
    assert big["size_bytes"] == 500
    assert big["folders"][0]["name"] == "nested"
    assert big["folders"][0]["size_bytes"] == 200


def test_folder_sizes_respects_top_n(tmp_path):
    for i in range(5):
        _write(tmp_path / f"d{i}" / "f.bin", b"x" * (i + 1))

    out = pc_control.run("folder_sizes", {"path": str(tmp_path), "top": 2}, "")

    assert [row["name"] for row in out["top"]] == ["d4", "d3"]


def test_folder_sizes_is_cached_until_refreshed(tmp_path):
    _write(tmp_path / "d" / "f.bin", b"x" * 10)

    first = pc_control.run("folder_sizes", {"path": str(tmp_path)}, "")
    second = pc_control.run("folder_sizes", {"path": str(tmp_path)}, "")
    fresh = pc_control.run("folder_sizes", {"path": str(tmp_path), "refresh": True}, "")

    assert first["cached"] is False
    assert second["cached"] is True
    assert fresh["cached"] is False


def test_folder_sizes_cache_expires(tmp_path, monkeypatch):
    _write(tmp_path / "d" / "f.bin", b"x" * 10)
    clock = [0.0]
    monkeypatch.setattr(pc_control, "_now", lambda: clock[0])

    pc_control.run("folder_sizes", {"path": str(tmp_path)}, "")
    clock[0] = pc_control._USAGE_TTL + 1
    again = pc_control.run("folder_sizes", {"path": str(tmp_path)}, "")

    assert again["cached"] is False


def test_folder_sizes_skips_placeholders(tmp_path, monkeypatch):
    _write(tmp_path / "real" / "f.bin", b"x" * 10)
    _write(tmp_path / "cloud" / "virtual.bin", b"x" * 9999)
    _write(tmp_path / "cloud-file.bin", b"x" * 9999)

    real_skip = pc_control._skip_stat

    def fake_skip(info):
        return info.st_size == 9999 or real_skip(info)  # stand-in for OneDrive

    monkeypatch.setattr(pc_control, "_skip_stat", fake_skip)

    out = pc_control.run("folder_sizes", {"path": str(tmp_path)}, "")

    assert out["size_bytes"] == 10
    assert out["files"] == 1
    assert out["skipped"] == 2


def test_windows_attributes_skip_reparse_points_and_placeholders():
    assert pc_control._skip_attributes(pc_control._REPARSE_POINT)
    assert pc_control._skip_attributes(pc_control._PLACEHOLDER_ATTRS)
    assert not pc_control._skip_attributes(0)
    assert not pc_control._skip_attributes(0x20)  # FILE_ATTRIBUTE_ARCHIVE


def test_folder_sizes_reports_truncated_when_over_budget(tmp_path, monkeypatch):
    _write(tmp_path / "a" / "f.bin", b"x" * 10)
    clock = iter([0.0] + [100.0] * 100)
    monkeypatch.setattr(pc_control, "_now", lambda: next(clock))

    out = pc_control.run("folder_sizes", {"path": str(tmp_path), "time_budget": 5}, "")

    assert out["truncated"] is True


def test_folder_sizes_rejects_missing_folder(tmp_path):
    out = pc_control.run("folder_sizes", {"path": str(tmp_path / "nope")}, "")

    assert "isn't a folder" in out


# -- duplicate files ------------------------------------------------------------


def test_find_duplicates_groups_identical_files_only(tmp_path, no_everything):
    same1 = _write(tmp_path / "a" / "one.bin", b"same content")
    same2 = _write(tmp_path / "b" / "two.bin", b"same content")
    _write(tmp_path / "c" / "other.bin", b"different!!!")  # same size, other bytes
    _write(tmp_path / "d" / "unique.bin", b"u")

    out = pc_control.run("find_duplicates", {"path": str(tmp_path)}, "")

    assert out["source"] == "walk"
    assert out["group_count"] == 1
    group = out["groups"][0]
    assert group["paths"] == sorted([str(same1), str(same2)])
    assert group["wasted_bytes"] == len(b"same content")
    assert out["total_wasted_bytes"] == len(b"same content")


def test_find_duplicates_reports_every_copy_of_a_triple(tmp_path, no_everything):
    paths = [_write(tmp_path / f"d{i}" / "f.bin", b"trio" * 100) for i in range(3)]

    out = pc_control.run("find_duplicates", {"path": str(tmp_path)}, "")

    group = out["groups"][0]
    assert group["paths"] == sorted(str(p) for p in paths)
    assert group["wasted_bytes"] == 2 * len(b"trio" * 100)


def test_find_duplicates_min_size_filters_small_files(tmp_path, no_everything):
    _write(tmp_path / "a.bin", b"tiny")
    _write(tmp_path / "b.bin", b"tiny")

    out = pc_control.run(
        "find_duplicates", {"path": str(tmp_path), "min_size": 100}, ""
    )

    assert out["groups"] == []
    assert out["total_wasted_bytes"] == 0


def test_find_duplicates_skips_placeholders(tmp_path, monkeypatch, no_everything):
    _write(tmp_path / "real.bin", b"data")
    cloud = _write(tmp_path / "cloud.bin", b"data")
    cloud_ino = os.lstat(cloud).st_ino

    real_skip = pc_control._skip_stat
    monkeypatch.setattr(
        pc_control,
        "_skip_stat",
        lambda info: info.st_ino == cloud_ino or real_skip(info),
    )

    out = pc_control.run("find_duplicates", {"path": str(tmp_path)}, "")

    assert out["groups"] == []
    assert out["files_seen"] == 1


def test_find_duplicates_does_not_count_hard_links_as_wasted(tmp_path, no_everything):
    original = _write(tmp_path / "a" / "f.bin", b"linked")
    link = tmp_path / "b" / "g.bin"
    link.parent.mkdir()
    try:
        os.link(original, link)
    except OSError:
        pytest.skip("hard links not supported here")

    out = pc_control.run("find_duplicates", {"path": str(tmp_path)}, "")

    assert out["groups"] == []
    assert out["files_seen"] == 1


def test_find_duplicates_uses_everything_when_available(tmp_path, monkeypatch):
    one = _write(tmp_path / "x" / "one.bin", b"dup")
    two = _write(tmp_path / "y" / "two.bin", b"dup")
    _write(tmp_path / "z" / "not-listed.bin", b"dup")

    monkeypatch.setattr(pc_control, "_everything_exe", lambda: "es.exe")
    monkeypatch.setattr(
        pc_control,
        "_everything_paths",
        lambda exe, root, deadline: [one, two],
    )

    out = pc_control.run("find_duplicates", {"path": str(tmp_path)}, "")

    assert out["source"] == "everything"
    assert out["groups"][0]["paths"] == sorted([str(one), str(two)])


def test_everything_paths_parses_relative_lines(tmp_path, monkeypatch):
    class Done:
        returncode = 0
        stdout = "sub/rel.bin\nother/rel.bin\n\n"

    monkeypatch.setattr(pc_control.subprocess, "run", lambda *a, **k: Done())

    paths = pc_control._everything_paths("es.exe", tmp_path, pc_control._now() + 5)

    assert paths == [tmp_path / "sub" / "rel.bin", tmp_path / "other" / "rel.bin"]


def test_find_duplicates_rejects_missing_folder(tmp_path):
    out = pc_control.run("find_duplicates", {"path": str(tmp_path / "nope")}, "")

    assert "isn't a folder" in out

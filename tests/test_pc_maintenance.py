"""Read-only PC maintenance checks: winget/Store parsing, pnputil, missing tools."""

import subprocess

from ultron.server import pc_control

WINGET_TABLE = """\
Name                  Id                    Version  Available   Source
-----------------------------------------------------------------------
Antigravity 2.43.0    Google.Antigravity    2.43.0   2.43.1      winget
Battle.net            Blizzard.BattleNet    Unknown  2.0.0.4232  winget
Something             Vendor.NoUpdate       Unknown  Unknown     winget
17 upgrades available.
"""

WINGET_EMPTY = """\
No installed package found matching input criteria.
"""

STORE_TABLE = """\
Name                  Id                    Version  Available   Source
-----------------------------------------------------------------------
Microsoft Photos      Microsoft.Photos      2024.1   2024.2      msstore
"""

STORE_SIGNIN = """\
The msstore source requires you to sign in to your Microsoft account.
"""

PNPUTIL_PROBLEMS = """\
Instance ID:                PCI\\VEN_8086&DEV_7A50\\3&11583659&0&FB
Device Description:         Intel(R) Quick SPI Host Controller - 7A50
Class Name:                 System devices
Manufacturer Name:          Intel
Status:                     Problem
Driver Name:                oem53.inf
Problem Code:               10 (CM_PROB_FAILED_START)

Instance ID:                SWD\\DRIVERENUM\\XTUComponent&3&2d50e3ae&0
Device Description:         Intel(R) XTU Component Device
Class Name:                 Software Component
Status:                     Problem
Problem Code:               32 (0x20) [CM_PROB_DISABLED_SERVICE]

Instance ID:                ACPI\\PNP0A08\\0
Device Description:         PCI Express Root Complex
Class Name:                 System devices
Status:                     OK
"""

PNPUTIL_CLEAN = """\
Instance ID:                ACPI\\PNP0A08\\0
Device Description:         PCI Express Root Complex
Class Name:                 System devices
Status:                     OK
"""

MAINTENANCE_TOOLS = (
    "outdated_winget_packages",
    "outdated_store_apps",
    "pending_windows_updates",
    "driver_problem_report",
    "pc_maintenance_summary",
)


def _fake_query(output, ok=True, error=""):
    def query(argv, timeout=180):
        return {
            "ok": ok,
            "output": output,
            "returncode": 0 if ok else None,
            "error": error,
        }

    return query


# -- the menu and the read-only rule -------------------------------------------


def test_maintenance_tools_are_in_the_menu():
    for name in MAINTENANCE_TOOLS:
        assert name in pc_control.NAMES


def test_every_maintenance_command_is_a_query(monkeypatch):
    """No handler may ever pass an install/uninstall verb to a shell."""
    calls = []

    def query(argv, timeout=180):
        calls.append(list(argv))
        return {"ok": True, "output": "", "returncode": 0, "error": ""}

    monkeypatch.setattr(pc_control, "_query", query)

    pc_control._winget_outdated()
    pc_control._store_outdated()
    pc_control._problem_devices()

    assert calls == [
        ["winget", "upgrade", "--include-unknown"],
        ["winget", "upgrade", "--source", "msstore"],
        ["pnputil", "/enum-devices", "/problem"],
    ]
    for argv in calls:
        assert not {"install", "uninstall", "update"} & set(argv)


# -- _query: missing tools and argv-only spawning ------------------------------


def test_query_missing_tool_does_not_spawn(monkeypatch):
    monkeypatch.setattr(pc_control.shutil, "which", lambda name: None)

    def boom(*args, **kwargs):
        raise AssertionError("a missing tool must never be spawned")

    monkeypatch.setattr(pc_control.subprocess, "run", boom)

    result = pc_control._query(["winget", "upgrade"])

    assert result["ok"] is False
    assert "winget is not installed or not on PATH" in result["error"]


def test_query_is_argv_only_and_hides_the_console(monkeypatch):
    seen = {}

    class Proc:
        stdout = "out"
        stderr = "err"
        returncode = 0

    def fake_run(argv, **kwargs):
        seen["argv"] = argv
        seen.update(kwargs)
        return Proc()

    monkeypatch.setattr(pc_control.shutil, "which", lambda name: "C:/fake/winget.exe")
    monkeypatch.setattr(pc_control.subprocess, "run", fake_run)
    monkeypatch.setattr(pc_control.sys, "platform", "win32")

    result = pc_control._query(["winget", "upgrade", "--include-unknown"])

    assert seen["argv"] == ["winget", "upgrade", "--include-unknown"]
    assert seen["creationflags"] == pc_control._CREATE_NO_WINDOW
    assert "shell" not in seen
    assert result == {
        "ok": True,
        "output": "outerr",
        "returncode": 0,
        "error": "",
    }


def test_query_reports_a_failure_instead_of_raising(monkeypatch):
    monkeypatch.setattr(pc_control.shutil, "which", lambda name: "C:/fake/pnputil.exe")

    def fake_run(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 180)

    monkeypatch.setattr(pc_control.subprocess, "run", fake_run)

    result = pc_control._query(["pnputil", "/enum-devices", "/problem"])

    assert result["ok"] is False
    assert "pnputil" in result["error"]


# -- winget / Store parsing ----------------------------------------------------


def test_parse_winget_table_keeps_names_with_spaces():
    rows = pc_control._parse_winget_upgrade(WINGET_TABLE)

    assert [row["id"] for row in rows] == [
        "Google.Antigravity",
        "Blizzard.BattleNet",
    ]
    assert rows[0] == {
        "name": "Antigravity 2.43.0",
        "id": "Google.Antigravity",
        "version": "2.43.0",
        "available": "2.43.1",
        "source": "winget",
    }
    # --include-unknown rows are kept; a row with no real Available is not.
    assert rows[1]["version"] == "Unknown"
    assert all(row["id"] != "Vendor.NoUpdate" for row in rows)


def test_parse_winget_empty_output():
    assert pc_control._parse_winget_upgrade("") == []
    assert pc_control._parse_winget_upgrade(WINGET_EMPTY) == []


def test_parse_store_upgrade_needs_signin():
    parsed = pc_control._parse_store_upgrade(STORE_SIGNIN)

    assert parsed == {"needs_signin": True, "packages": []}


def test_parse_store_upgrade_table():
    parsed = pc_control._parse_store_upgrade(STORE_TABLE)

    assert parsed["needs_signin"] is False
    assert [(p["id"], p["available"]) for p in parsed["packages"]] == [
        ("Microsoft.Photos", "2024.2")
    ]


# -- pnputil parsing -----------------------------------------------------------


def test_parse_pnputil_problem_devices():
    devices = pc_control._parse_pnputil_problem(PNPUTIL_PROBLEMS)

    assert len(devices) == 2
    assert devices[0]["description"] == "Intel(R) Quick SPI Host Controller - 7A50"
    assert devices[0]["problem_code"] == "10"
    assert devices[0]["problem"] == "CM_PROB_FAILED_START"
    assert devices[1]["problem"] == "CM_PROB_DISABLED_SERVICE"


def test_parse_pnputil_clean_machine():
    assert pc_control._parse_pnputil_problem(PNPUTIL_CLEAN) == []
    assert pc_control._parse_pnputil_problem("") == []


# -- tool handlers -------------------------------------------------------------


def test_winget_tool_reports_updates(monkeypatch):
    monkeypatch.setattr(pc_control, "_query", _fake_query(WINGET_TABLE))

    text = pc_control.run("outdated_winget_packages", {}, "")

    assert "2 winget package(s) can be updated" in text
    assert "Antigravity 2.43.0 (Google.Antigravity): 2.43.0 -> 2.43.1" in text


def test_winget_tool_missing_winget(monkeypatch):
    monkeypatch.setattr(
        pc_control,
        "_query",
        _fake_query("", ok=False, error="winget is not installed or not on PATH."),
    )

    assert (
        pc_control.run("outdated_winget_packages", {}, "")
        == "winget is not installed or not on PATH."
    )


def test_store_tool_reports_signin_without_prompting(monkeypatch):
    monkeypatch.setattr(pc_control, "_query", _fake_query(STORE_SIGNIN))

    text = pc_control.run("outdated_store_apps", {}, "")

    assert "sign-in is required" in text
    assert "open the Store" in text


def test_store_tool_reports_updates(monkeypatch):
    monkeypatch.setattr(pc_control, "_query", _fake_query(STORE_TABLE))

    text = pc_control.run("outdated_store_apps", {}, "")

    assert "1 Store app(s) can be updated" in text
    assert "Microsoft.Photos" in text


def test_driver_tool_is_report_only(monkeypatch):
    monkeypatch.setattr(pc_control, "_query", _fake_query(PNPUTIL_PROBLEMS))

    text = pc_control.run("driver_problem_report", {}, "")

    assert "2 device(s) report a driver problem" in text
    assert "Intel(R) XTU Component Device" in text
    assert "never install or update drivers" in text


def test_driver_tool_clean_machine(monkeypatch):
    monkeypatch.setattr(pc_control, "_query", _fake_query(PNPUTIL_CLEAN))

    assert pc_control.run("driver_problem_report", {}, "") == (
        "No devices report a driver problem."
    )


def test_pending_updates_tool_lists_titles(monkeypatch):
    def fake_updates():
        return [{"title": f"Update {i}"} for i in range(12)]

    monkeypatch.setattr(pc_control.sys, "platform", "win32")
    monkeypatch.setattr(pc_control, "_com_pending_updates", fake_updates)

    text = pc_control.run("pending_windows_updates", {}, "")

    assert "12 pending Windows update(s)" in text
    assert "Update 0" in text
    assert "Update 11" not in text  # only the first ten are shown
    assert "(+2 more)" in text


def test_pending_updates_tool_reports_com_failure(monkeypatch):
    def refuse():
        raise OSError("COM Search failed: Windows said 0x80070422")

    monkeypatch.setattr(pc_control.sys, "platform", "win32")
    monkeypatch.setattr(pc_control, "_com_pending_updates", refuse)

    text = pc_control.run("pending_windows_updates", {}, "")

    assert "Could not check Windows updates" in text
    assert "0x80070422" in text


def test_pending_updates_tool_off_windows(monkeypatch):
    monkeypatch.setattr(pc_control.sys, "platform", "linux")

    text = pc_control.run("pending_windows_updates", {}, "")

    assert "only runs on Windows" in text


def test_summary_runs_every_check(monkeypatch):
    monkeypatch.setattr(
        pc_control,
        "_winget_outdated",
        lambda: {"ok": True, "error": "", "packages": [{"name": "A"}], "note": ""},
    )
    monkeypatch.setattr(
        pc_control,
        "_store_outdated",
        lambda: {
            "ok": True,
            "error": "",
            "needs_signin": False,
            "packages": [],
            "note": "",
        },
    )
    monkeypatch.setattr(
        pc_control,
        "_pending_windows_updates",
        lambda: {"ok": True, "error": "", "count": 1, "updates": [{"title": "U"}]},
    )
    monkeypatch.setattr(
        pc_control,
        "_problem_devices",
        lambda: {"ok": True, "error": "", "devices": []},
    )

    text = pc_control.run("pc_maintenance_summary", {}, "")

    assert "winget: 1 package(s) can be updated" in text
    assert "Store apps: up to date" in text
    assert "Windows updates: 1 pending" in text
    assert "Devices: no driver problems reported" in text
    assert "Nothing was installed or changed" in text


def test_summary_reports_missing_tools(monkeypatch):
    missing = "winget is not installed or not on PATH."
    monkeypatch.setattr(
        pc_control,
        "_winget_outdated",
        lambda: {"ok": False, "error": missing, "packages": [], "note": ""},
    )
    monkeypatch.setattr(
        pc_control,
        "_store_outdated",
        lambda: {
            "ok": False,
            "error": missing,
            "needs_signin": False,
            "packages": [],
            "note": "",
        },
    )
    monkeypatch.setattr(
        pc_control,
        "_pending_windows_updates",
        lambda: {"ok": False, "error": "no COM", "count": 0, "updates": []},
    )
    monkeypatch.setattr(
        pc_control,
        "_problem_devices",
        lambda: {
            "ok": False,
            "error": "pnputil is not installed or not on PATH.",
            "devices": [],
        },
    )

    text = pc_control.run("pc_maintenance_summary", {}, "")

    assert f"winget: {missing}" in text
    assert "Windows updates: no COM" in text
    assert "pnputil is not installed" in text

"""Settings: [session_copilot] is applied from config.toml and mapped to the copilot."""

from __future__ import annotations

from ultron.session_copilot import CopilotSettings


def test_settings_defaults():
    settings = CopilotSettings()
    assert settings.interval_minutes == 60
    assert settings.interval_seconds == 3600.0
    assert settings.propose_only is True


def test_from_config_reads_section(tmp_path):
    from ultron.core import config as config_mod

    path = tmp_path / "config.toml"
    path.write_text(
        "[session_copilot]\n"
        'target_title = "RustDesk"\n'
        'target_process = "RustDesk.exe"\n'
        "interval_minutes = 15\n"
        'kanban_command = "kanban list --open"\n'
        'mcp_servers = \'{"name": "orca", "command": "orca", "args": ["mcp"]}\'\n'
        "screenshot = true\n",
        encoding="utf-8",
    )
    config_mod.load_config.cache_clear()
    try:
        config = config_mod.load_config(path)
    finally:
        config_mod.load_config.cache_clear()
    settings = CopilotSettings.from_config(config)
    assert settings.target_title == "RustDesk"
    assert settings.target_process == "RustDesk.exe"
    assert settings.interval_minutes == 15
    assert settings.interval_seconds == 900.0
    assert settings.kanban_command == "kanban list --open"
    assert "orca" in settings.mcp_servers
    assert settings.screenshot is True


def test_from_config_tolerates_missing_section():
    class Bare:
        pass

    assert CopilotSettings.from_config(Bare()) == CopilotSettings()

"""The settings window's PowerShell half, run headlessly.

The window itself needs a desktop (WPF is Windows-only), but everything the
window *decides* - the payload it builds, the entry it selects, the sentence it
shows, the words the module is called with - is a plain function that can run on
any PowerShell. Those are what these cases cover, plus one structural check on
the XAML: every control the code looks up by name must exist, and only once.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

_GUI = Path(__file__).parents[1] / "deploy" / "windows" / "setup-gui.ps1"
_POWERSHELL = (
    os.environ.get("OPENJARVIS_TEST_PWSH")
    or shutil.which("powershell")
    or shutil.which("pwsh")
)
pytestmark = pytest.mark.skipif(not _POWERSHELL, reason="PowerShell is not installed")

_PURE = (
    "Resolve-SetupInvocation",
    "Invoke-SetupUi",
    "Get-SetupFieldMap",
    "New-SetupPayload",
    "Select-SetupProvider",
    "Get-SetupModelList",
    "Get-SetupApiBase",
    "Get-KeyStateText",
    "Get-SetupXaml",
    "Get-SetupXamlNames",
)

_HARNESS = r"""
param([string]$Gui, [string]$Case)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$tokens = $null
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    $Gui, [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
$wanted = @(
    'Resolve-SetupInvocation', 'Invoke-SetupUi', 'Get-SetupFieldMap',
    'New-SetupPayload', 'Select-SetupProvider', 'Get-SetupModelList',
    'Get-SetupApiBase', 'Get-KeyStateText', 'Get-SetupXaml',
    'Get-SetupXamlNames')
$definitions = $ast.FindAll({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $node.Name -in $wanted
}, $true)
foreach ($definition in $definitions) { Invoke-Expression $definition.Extent.Text }
if ($definitions.Count -ne $wanted.Count) {
    throw "Only $($definitions.Count) of $($wanted.Count) functions were found; the script was renamed or reshaped."
}

# Stand-in for `uv run --project ... python -m ultron.setup_ui`: records what it
# was asked, and answers with whatever the case says the module printed.
$global:Seen = @()
$global:TempPath = ''
function uv {
    $global:Seen = @($args)
    $global:LASTEXITCODE = 0
    $payloadArg = @($args | Where-Object { $_ -is [string] -and $_.StartsWith('@') })
    if ($payloadArg.Count -eq 1) {
        $global:TempPath = $payloadArg[0].Substring(1)
        $global:PayloadText = [System.IO.File]::ReadAllText($global:TempPath)
    }
    switch ($Case) {
        'ui-error' {
            $global:LASTEXITCODE = 1
            '{"error": "the module said no"}'
        }
        'ui-garbage' {
            $global:LASTEXITCODE = 1
            'Traceback (most recent call last): boom'
        }
        default { '{"saved": "C:\\Users\\x\\cloud-keys.env", "warnings": []}' }
    }
}

function Out-Result { param($Value) $Value | ConvertTo-Json -Compress -Depth 6 }

switch ($Case) {
    'invocation-uv' {
        Out-Result (Resolve-SetupInvocation -SrcDir 'C:\Ultron\src')
    }
    'invocation-python' {
        Out-Result (Resolve-SetupInvocation -SrcDir 'C:\Ultron\src' -Python 'C:\Python\python.exe')
    }
    'field-map' {
        Out-Result @{ keys = @((Get-SetupFieldMap).Keys); values = @((Get-SetupFieldMap).Values) }
    }
    'payload-missing' {
        $text = New-SetupPayload -Values @{ ProviderBox = 'nvidia'; KeyBox = 'k'; ModelBox = 'm' }
        Out-Result @{ text = $text; parsed = ($text | ConvertFrom-Json) }
    }
    'payload-object' {
        Out-Result (New-SetupPayload -Values @{ provider = 'glm'; city = 'Leeds' } -AsObject)
    }
    'provider-index' {
        $list = @(
            [pscustomobject]@{ provider = 'nvidia' },
            [pscustomobject]@{ provider = 'glm' }
        )
        Out-Result @{
            found   = Select-SetupProvider -Providers $list -Current 'glm'
            missing = Select-SetupProvider -Providers $list -Current 'openai'
            empty   = Select-SetupProvider -Providers $list -Current ''
        }
    }
    'model-list' {
        $nvidia = [pscustomobject]@{
            provider = 'nvidia'; default_model = 'nvidia/nemotron-3.5-lightning-30b-a3b'
        }
        $glm = [pscustomobject]@{ provider = 'glm'; default_model = 'glm-5.3-flash' }
        $custom = [pscustomobject]@{ provider = 'custom'; default_model = '' }
        Out-Result @{
            same     = Get-SetupModelList -Choice $nvidia -SavedModel 'nvidia/other' -SavedProvider 'nvidia'
            switched = Get-SetupModelList -Choice $glm -SavedModel 'nvidia/other' -SavedProvider 'nvidia'
            nothing  = Get-SetupModelList -Choice $custom -SavedModel '' -SavedProvider ''
            savedIsDefault = (Get-SetupModelList -Choice $nvidia -SavedModel 'nvidia/nemotron-3.5-lightning-30b-a3b' -SavedProvider 'nvidia').Items.Count
        }
    }
    'api-base' {
        $nvidia = [pscustomobject]@{
            provider = 'nvidia'; base_url = 'https://integrate.api.nvidia.com/v1'
        }
        $custom = [pscustomobject]@{ provider = 'custom'; base_url = '' }
        Out-Result @{
            fresh    = Get-SetupApiBase -Choice $nvidia
            override = Get-SetupApiBase -Choice $nvidia -SavedBase 'https://proxy.internal/v1' -SavedProvider 'nvidia'
            other    = Get-SetupApiBase -Choice $nvidia -SavedBase 'https://proxy.internal/v1' -SavedProvider 'glm'
            custom   = Get-SetupApiBase -Choice $custom
            typed    = Get-SetupApiBase -Choice $custom -SavedBase 'https://lmstudio.local:1234/v1' -SavedProvider 'custom'
        }
    }
    'key-state' {
        Out-Result @{
            none = Get-KeyStateText -KeyName '' -IsSet $false -Masked ''
            set  = Get-KeyStateText -KeyName 'NVIDIA_API_KEY' -IsSet $true -Masked 'nvapi-...abcd'
            unset = Get-KeyStateText -KeyName 'NVIDIA_API_KEY' -IsSet $false -Masked ''
        }
    }
    'xaml' {
        $doc = New-Object System.Xml.XmlDocument
        $doc.LoadXml((Get-SetupXaml))
        $ns = New-Object System.Xml.XmlNamespaceManager($doc.NameTable)
        $ns.AddNamespace('p', 'http://schemas.microsoft.com/winfx/2006/xaml/presentation')
        $ns.AddNamespace('x', 'http://schemas.microsoft.com/winfx/2006/xaml')
        $xamlNs = 'http://schemas.microsoft.com/winfx/2006/xaml'
        $named = @($doc.SelectNodes('//*[@x:Name]', $ns) |
            ForEach-Object { $_.GetAttribute('Name', $xamlNs) })
        $rows = @($doc.SelectNodes('//p:Grid.RowDefinitions/p:RowDefinition', $ns)).Count
        # Grid.Row is unprefixed, so it is in no namespace: @p:Grid.Row finds
        # nothing and the check would pass without checking anything.
        $used = @($doc.SelectNodes('//*[@Grid.Row]') |
            ForEach-Object { [int] $_.GetAttribute('Grid.Row') } |
            Sort-Object -Unique)
        Out-Result @{
            named   = $named
            wanted  = @(Get-SetupXamlNames)
            rows    = $rows
            highest = ($used | Select-Object -Last 1)
            buttons = @($doc.SelectNodes('//p:Button', $ns) | ForEach-Object { $_.GetAttribute('Content') })
        }
    }
    'ui-ok' {
        $r = Invoke-SetupUi -SrcDir 'C:\Ultron\src' -Command 'apply' -Payload '{"api_key": "nvapi-SECRETVALUE"}'
        Out-Result @{
            ok      = $r.ok
            data    = $r.data
            seen    = $global:Seen
            payload = $global:PayloadText
            kept    = (Test-Path -LiteralPath $global:TempPath)
        }
    }
    'ui-error' {
        $r = Invoke-SetupUi -SrcDir 'C:\Ultron\src' -Command 'apply' -Payload '{}'
        Out-Result @{ ok = $r.ok; error = $r.error; kept = (Test-Path -LiteralPath $global:TempPath) }
    }
    'ui-garbage' {
        $r = Invoke-SetupUi -SrcDir 'C:\Ultron\src' -Command 'describe'
        Out-Result @{ ok = $r.ok; error = $r.error }
    }
    'ui-no-payload' {
        $r = Invoke-SetupUi -SrcDir 'C:\Ultron\src' -Command 'describe'
        Out-Result @{ ok = $r.ok; seen = $global:Seen }
    }
    default { throw "Unknown case $Case" }
}
"""


def _run_case(tmp_path: Path, case: str) -> dict:
    script = tmp_path / "gui.ps1"
    script.write_text(_HARNESS)
    result = subprocess.run(
        [
            _POWERSHELL,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(script),
            "-Gui",
            str(_GUI),
            "-Case",
            case,
        ],
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_uv_is_the_default_way_to_reach_the_module(tmp_path):
    assert _run_case(tmp_path, "invocation-uv") == {
        "File": "uv",
        "Prefix": [
            "run",
            "--project",
            "C:\\Ultron\\src",
            "python",
            "-m",
            "ultron.setup_ui",
        ],
    }


def test_a_given_python_is_used_instead_of_uv(tmp_path):
    assert _run_case(tmp_path, "invocation-python") == {
        "File": "C:\\Python\\python.exe",
        "Prefix": ["-m", "ultron.setup_ui"],
    }


def test_every_settings_field_maps_to_a_module_key(tmp_path):
    result = _run_case(tmp_path, "field-map")
    assert result["values"] == [
        "provider",
        "api_base",
        "api_key",
        "model",
        "ollama_host",
        "local_model",
        "creator",
        "city",
    ]
    assert len(set(result["values"])) == len(result["values"])


def test_unfilled_fields_are_sent_empty_rather_than_dropped(tmp_path):
    """A cleared field is an answer; dropping it would silently keep the old one."""
    result = _run_case(tmp_path, "payload-missing")
    parsed = result["parsed"]
    assert parsed["provider"] == "nvidia"
    assert parsed["model"] == "m"
    assert parsed["creator"] == ""
    assert parsed["api_base"] == ""


def test_payload_accepts_module_key_names_as_well_as_control_names(tmp_path):
    assert _run_case(tmp_path, "payload-object") == {
        "provider": "glm",
        "api_base": "",
        "api_key": "",
        "model": "",
        "ollama_host": "",
        "local_model": "",
        "creator": "",
        "city": "Leeds",
    }


def test_the_current_provider_is_preselected_and_an_unknown_one_is_not(tmp_path):
    assert _run_case(tmp_path, "provider-index") == {
        "found": 1,
        "missing": 0,
        "empty": 0,
    }


def test_a_saved_model_is_offered_only_for_its_own_provider(tmp_path):
    """Showing an NVIDIA name under Gemini offers a model that choice rejects."""
    result = _run_case(tmp_path, "model-list")
    assert result["same"] == {
        "Items": ["nvidia/nemotron-3.5-lightning-30b-a3b", "nvidia/other"],
        "Selected": "nvidia/other",
    }
    assert result["switched"] == {
        "Items": ["glm-5.3-flash"],
        "Selected": "glm-5.3-flash",
    }
    # Nothing to offer and nothing saved: an empty box, which is what `custom`
    # starts as, because the user has to name a model that choice serves.
    assert result["nothing"] == {"Items": [], "Selected": ""}
    # The saved model is not listed twice when it is also the default.
    assert result["savedIsDefault"] == 1


def test_a_saved_address_is_shown_and_stays_editable(tmp_path):
    """Showing the table's address instead would replace the override on save."""
    result = _run_case(tmp_path, "api-base")
    assert result["fresh"] == {
        "Text": "https://integrate.api.nvidia.com/v1",
        "IsReadOnly": True,
    }
    assert result["override"] == {
        "Text": "https://proxy.internal/v1",
        "IsReadOnly": False,
    }
    # Saved under a different provider: it belongs to that one, not this one.
    assert result["other"] == {
        "Text": "https://integrate.api.nvidia.com/v1",
        "IsReadOnly": True,
    }
    # `custom` has no address of its own, so the box is always the user's.
    assert result["custom"] == {"Text": "", "IsReadOnly": False}
    assert result["typed"] == {
        "Text": "https://lmstudio.local:1234/v1",
        "IsReadOnly": False,
    }


def test_the_key_hint_never_shows_more_than_the_mask(tmp_path):
    result = _run_case(tmp_path, "key-state")
    assert result["none"] == "This choice needs no key."
    assert "not set" in result["unset"]
    assert "NVIDIA_API_KEY" in result["set"]
    assert "nvapi-...abcd" in result["set"]


def test_the_window_names_match_the_controls_it_looks_up(tmp_path):
    result = _run_case(tmp_path, "xaml")
    assert sorted(result["named"]) == sorted(result["wanted"])
    assert len(set(result["named"])) == len(result["named"])


def test_every_xaml_row_is_declared(tmp_path):
    """A control in an undeclared row lands on top of another one at runtime."""
    result = _run_case(tmp_path, "xaml")
    assert result["highest"] < result["rows"]


def test_the_two_buttons_in_the_markup_are_the_lookups(tmp_path):
    assert sorted(_run_case(tmp_path, "xaml")["buttons"]) == [
        "Check key",
        "Find models",
    ]


def test_a_key_never_goes_on_the_command_line(tmp_path):
    """argv is readable by every process on the machine; the payload is not."""
    result = _run_case(tmp_path, "ui-ok")
    assert result["ok"] is True
    assert result["data"]["saved"].endswith("cloud-keys.env")
    assert "nvapi-SECRETVALUE" not in " ".join(result["seen"])
    assert "@" in " ".join(result["seen"])
    assert json.loads(result["payload"])["api_key"] == "nvapi-SECRETVALUE"


def test_the_payload_file_is_deleted_after_the_call(tmp_path):
    ok = _run_case(tmp_path, "ui-ok")
    assert ok["kept"] is False
    assert _run_case(tmp_path, "ui-error")["kept"] is False


def test_a_module_error_becomes_a_message_not_an_exception(tmp_path):
    result = _run_case(tmp_path, "ui-error")
    assert result["ok"] is False
    assert result["error"] == "the module said no"


def test_output_that_is_not_json_is_reported_as_failure(tmp_path):
    result = _run_case(tmp_path, "ui-garbage")
    assert result["ok"] is False
    assert "Traceback" in result["error"]


def test_a_command_with_no_payload_passes_no_file(tmp_path):
    result = _run_case(tmp_path, "ui-no-payload")
    assert result["ok"] is True
    assert result["seen"] == [
        "run",
        "--project",
        "C:\\Ultron\\src",
        "python",
        "-m",
        "ultron.setup_ui",
        "describe",
    ]

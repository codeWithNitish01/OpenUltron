#Requires -Version 5.1
<#
.SYNOPSIS
    Ultron settings window - the answers Ultron needs to think, in one window.

.DESCRIPTION
    A WPF window over the same settings the console setup asks for, so the
    installer can finish without a wall of questions and the settings can be
    changed later without editing a file by hand.

    Nothing here knows what a setting means: every question, every default and
    every write goes through `python -m ultron.setup_ui`, the same module the
    console setup and `ultron model use` use. This script draws the window and
    nothing else. That is why it has no opinion about which providers exist, and
    why a provider added later shows up here without touching this file.

    Works on the PowerShell that ships with Windows: WPF is part of .NET
    Framework, so there is nothing to install first.

.PARAMETER SrcDir
    The Ultron checkout (`<installRoot>\src`). Defaults to this script's
    ..\..\.. so a run from a clone works too.

.PARAMETER Python
    A python.exe to use directly, instead of `uv run --project <SrcDir>`.
    Only useful when uv is not on PATH.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -STA -File setup-gui.ps1

.EXAMPLE
    # Just print what the window would show, then exit (no window).
    powershell -File setup-gui.ps1 -Describe
#>

[CmdletBinding()]
param(
    [string] $SrcDir = '',
    [string] $Python = '',
    [switch] $Describe
)

$ErrorActionPreference = 'Stop'

# ---------------------------------------------------------------------------
# Talking to python
# ---------------------------------------------------------------------------

# `uv run --project <src> python -m ultron.setup_ui <command> [json]`.
#
# One code path whether or not the venv exists yet: uv makes one if it has to,
# and the installer has already run `uv sync` by the time this window opens.
# The argument travels as a JSON file rather than on the command line, because
# an argument is visible to every process on the machine and a key is not
# something to publish to the process list.
function Resolve-SetupInvocation {
    param(
        [Parameter(Mandatory)] [string] $SrcDir,
        [string] $Python = ''
    )
    if ($Python) {
        return @{ File = $Python; Prefix = @('-m', 'ultron.setup_ui') }
    }
    return @{ File = 'uv'; Prefix = @('run', '--project', $SrcDir, 'python', '-m', 'ultron.setup_ui') }
}

function Invoke-SetupUi {
    <#
        Run one setup_ui command. Always returns an object with ok/data/error:

          @{ ok = $true;  data = <parsed json> }
          @{ ok = $false; error = 'the reason, as the module gave it' }

        Never throws for a module-level failure: a window with no console has
        to be able to show the reason in its own log pane.
    #>
    param(
        [Parameter(Mandatory)] [string] $SrcDir,
        [Parameter(Mandatory)] [string] $Command,
        [string] $Payload = '',
        [string] $Python = ''
    )

    $call = Resolve-SetupInvocation -SrcDir $SrcDir -Python $Python
    $arguments = @($call.Prefix) + @($Command)

    $temp = $null
    $errFile = $null
    try {
        if ($Payload) {
            $temp = [System.IO.Path]::GetTempFileName()
            # UTF8 without a BOM would be nicer, but the reader tolerates a BOM
            # (utf-8-sig) and Set-Content -Encoding UTF8 is the one form that
            # behaves the same on 5.1 and 7.
            Set-Content -LiteralPath $temp -Value $Payload -Encoding UTF8
            $arguments += "@$temp"
        }

        # stderr goes to its own file rather than into the same pipe: `uv run`
        # announces itself on stderr, and merging it into the JSON would turn
        # every successful call into a parse failure.
        $errFile = [System.IO.Path]::GetTempFileName()
        $output = & $call.File @arguments 2> $errFile | Out-String
        $exit = $LASTEXITCODE

        $parsed = $null
        try {
            $parsed = $output | ConvertFrom-Json
        } catch {
            $parsed = $null
        }

        if ($parsed -and $parsed.PSObject.Properties['error']) {
            return @{ ok = $false; error = [string] $parsed.error }
        }
        if ($exit -ne 0 -or -not $parsed) {
            # ReadAllText, not Get-Content -Raw: on an empty file the latter
            # gives $null, and its .Trim() would throw away the real message.
            $stderrText = ''
            if (Test-Path -LiteralPath $errFile) {
                $stderrText = [System.IO.File]::ReadAllText($errFile)
            }
            $detail = (@([string] $output, $stderrText) | ForEach-Object { $_.Trim() } | Where-Object { $_ }) -join ' '
            if (-not $detail) { $detail = "exit code $exit and no output" }
            return @{ ok = $false; error = $detail }
        }
        return @{ ok = $true; data = $parsed }
    } catch {
        return @{ ok = $false; error = $_.Exception.Message }
    } finally {
        foreach ($path in @($temp, $errFile)) {
            if ($path -and (Test-Path -LiteralPath $path)) {
                Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
            }
        }
    }
}

# ---------------------------------------------------------------------------
# The answers the window collects
# ---------------------------------------------------------------------------

# The window's fields, in order: control name -> the setup_ui key it fills.
# Keeping the mapping in one place is what makes New-SetupPayload testable
# without a window at all.
function Get-SetupFieldMap {
    return [ordered]@{
        ProviderBox   = 'provider'
        ApiBaseBox    = 'api_base'
        KeyBox        = 'api_key'
        ModelBox      = 'model'
        OllamaBox     = 'ollama_host'
        LocalModelBox = 'local_model'
        NameBox       = 'creator'
        CityBox       = 'city'
    }
}

# Build the JSON payload for `create`/`apply` from a name -> value table (or
# from anything with the same keys, such as the window's controls).
#
# Empty strings are kept, not dropped: clearing the city is a real answer, and
# dropping the key would leave the old one in the file with no way to see that
# the user meant to remove it. An empty api_key is the exception - it means
# "leave the stored one alone", which the module documents.
function New-SetupPayload {
    param(
        [Parameter(Mandatory)] [hashtable] $Values,
        [switch] $AsObject
    )
    $fields = Get-SetupFieldMap
    $payload = [ordered]@{}
    foreach ($control in $fields.Keys) {
        $key = $fields[$control]
        $value = ''
        if ($Values.ContainsKey($control)) { $value = $Values[$control] }
        elseif ($Values.ContainsKey($key)) { $value = $Values[$key] }
        $payload[$key] = if ($null -eq $value) { '' } else { [string] $value }
    }
    if ($AsObject) { return $payload }
    return ($payload | ConvertTo-Json -Compress)
}

# What to put in the provider dropdown, and which entry to select.
function Select-SetupProvider {
    param(
        [Parameter(Mandatory)] [object[]] $Providers,
        [string] $Current = ''
    )
    $index = 0
    for ($i = 0; $i -lt $Providers.Count; $i++) {
        if ([string] $Providers[$i].provider -eq $Current) { $index = $i; break }
    }
    return $index
}

# The models to offer for a choice, and which one to select.
#
# The saved model is offered only while the saved provider is still the chosen
# one: an NVIDIA model name shown under Gemini reads as a model that choice
# offers, and saving it would pin a name the provider rejects.
function Get-SetupModelList {
    param(
        [AllowNull()] [object] $Choice,
        [AllowEmptyString()] [string] $SavedModel = '',
        [AllowEmptyString()] [string] $SavedProvider = ''
    )
    $default = ''
    $provider = ''
    if ($Choice) {
        $default = [string] $Choice.default_model
        $provider = [string] $Choice.provider
    }

    $model = ''
    if ($provider -eq $SavedProvider) { $model = $SavedModel }

    $items = @()
    foreach ($candidate in @($default, $model)) {
        if ($candidate -and $items -notcontains $candidate) { $items += $candidate }
    }
    $selected = if ($model) { $model } else { $default }
    return @{ Items = $items; Selected = $selected }
}

# The address box: which address is in effect, and whether typing over it makes
# sense.
#
# A saved address belongs to the provider it was saved under, and it is an
# override only when that choice has an address of its own (a proxy in front of
# NVIDIA, say). Showing the table's address instead would silently replace the
# override on the next save.
function Get-SetupApiBase {
    param(
        [AllowNull()] [object] $Choice,
        [AllowEmptyString()] [string] $SavedBase = '',
        [AllowEmptyString()] [string] $SavedProvider = ''
    )
    $own = ''
    $provider = ''
    if ($Choice) {
        $own = [string] $Choice.base_url
        $provider = [string] $Choice.provider
    }

    $saved = ''
    if ($provider -eq $SavedProvider) { $saved = $SavedBase }

    # A stored address wins while it is the one this provider will call; with
    # none, the choice's own address is what will be used and needs no typing.
    $text = if ($saved) { $saved } else { $own }
    $readOnly = (-not $saved) -and [bool] $own
    return @{ Text = $text; IsReadOnly = $readOnly }
}

# The sentence under the key box. Never the key itself, not even a prefix.
function Get-KeyStateText {
    param(
        # Empty is a real answer: "Local only" and OmniRoute need no key, and
        # [Parameter(Mandatory)] would refuse the empty string outright.
        [AllowEmptyString()] [string] $KeyName,
        [Parameter(Mandatory)] [bool] $IsSet,
        [AllowEmptyString()] [string] $Masked
    )
    if (-not $KeyName) { return 'This choice needs no key.' }
    if ($IsSet) { return "$KeyName is set ($Masked). Leave empty to keep it." }
    return "$KeyName is not set yet."
}

# ---------------------------------------------------------------------------
# The window
# ---------------------------------------------------------------------------

# XAML is a single-quoted here-string so nothing in it is expanded.
function Get-SetupXaml {
    return @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Ultron settings" Height="700" Width="560"
        WindowStartupLocation="CenterScreen" Background="#FFFFFF"
        FontFamily="Segoe UI" FontSize="13">
  <Grid Margin="16">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
    </Grid.RowDefinitions>

    <TextBlock Grid.Row="0" FontSize="18" FontWeight="SemiBold" Text="Ultron settings"/>
    <TextBlock Grid.Row="1" Margin="0,4,0,12" Foreground="#555555" TextWrapping="Wrap"
               Text="Which AI Ultron thinks with, and the few things it needs to know about this PC. Every field may be left as it is."/>

    <TextBlock Grid.Row="2" Margin="0,0,0,4" Text="AI"/>
    <ComboBox Grid.Row="3" x:Name="ProviderBox" Margin="0,0,0,8"/>

    <Grid Grid.Row="4">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <PasswordBox Grid.Column="0" x:Name="KeyBox" Margin="0,0,8,2"/>
      <Button Grid.Column="1" x:Name="CheckButton" Width="96" Content="Check key"/>
    </Grid>

    <TextBlock Grid.Row="5" x:Name="KeyState" Margin="0,0,0,4" Foreground="#555555" TextWrapping="Wrap" Text=""/>

    <TextBlock Grid.Row="6" Margin="0,4,0,4" Text="Address"/>
    <TextBox Grid.Row="7" x:Name="ApiBaseBox" Margin="0,0,0,8"/>

    <TextBlock Grid.Row="8" Margin="0,4,0,4" Text="Model"/>
    <ComboBox Grid.Row="9" x:Name="ModelBox" IsEditable="True" Margin="0,0,0,8"/>

    <Grid Grid.Row="10" Margin="0,4,0,4">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock Grid.Column="0" VerticalAlignment="Center" Text="Ollama"/>
      <TextBox Grid.Column="1" x:Name="OllamaBox" Margin="8,0"/>
      <Button Grid.Column="2" x:Name="OllamaButton" Width="96" Content="Find models"/>
    </Grid>

    <TextBlock Grid.Row="11" Margin="0,4,0,4" Text="Model that answers offline"/>
    <ComboBox Grid.Row="12" x:Name="LocalModelBox" IsEditable="True" Margin="0,0,0,8"/>

    <Grid Grid.Row="13" Margin="0,4,0,8">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="*"/>
      </Grid.ColumnDefinitions>
      <TextBlock Grid.Column="0" VerticalAlignment="Center" Text="Your name"/>
      <TextBox Grid.Column="1" x:Name="NameBox" Margin="8,0,16,0"/>
      <TextBlock Grid.Column="2" VerticalAlignment="Center" Text="City"/>
      <TextBox Grid.Column="3" x:Name="CityBox" Margin="8,0,0,0"/>
    </Grid>

    <TextBox Grid.Row="14" x:Name="LogBox" IsReadOnly="True" AcceptsReturn="True"
             VerticalScrollBarVisibility="Auto" FontFamily="Consolas" FontSize="12"
             Background="#FAFAFA" BorderBrush="#DDDDDD" Text=""/>
  </Grid>
</Window>
'@
}

# The two extra controls that are not a settings field. Kept out of
# Get-SetupFieldMap so the payload builder stays about settings.
function Get-SetupXamlNames {
    return @(
        'ProviderBox', 'KeyBox', 'KeyState', 'CheckButton', 'ModelBox',
        'ApiBaseBox', 'OllamaBox', 'OllamaButton', 'LocalModelBox',
        'NameBox', 'CityBox', 'LogBox'
    )
}

function Add-SetupLog {
    param(
        [Parameter(Mandatory)] $LogBox,
        [Parameter(Mandatory)] [string] $Message
    )
    $LogBox.AppendText($Message + "`r`n")
    $LogBox.ScrollToEnd()
}

function Show-SetupWindow {
    param(
        [Parameter(Mandatory)] [string] $SrcDir,
        [string] $Python = ''
    )

    Add-Type -AssemblyName PresentationFramework
    Add-Type -AssemblyName PresentationCore
    Add-Type -AssemblyName WindowsBase

    $window = [System.Windows.Markup.XamlReader]::Parse((Get-SetupXaml))

    $ui = @{}
    foreach ($name in (Get-SetupXamlNames)) {
        $ui[$name] = $window.FindName($name)
        if (-not $ui[$name]) {
            throw "The window is missing its $name control; setup-gui.ps1 and its XAML are out of step."
        }
    }

    $fields = Get-SetupFieldMap
    $state = @{ Providers = @(); Current = $null }

    # -- filling the window -------------------------------------------------

    function Complete-SetupLoad {
        param($Result)
        if (-not $Result.ok) {
            Add-SetupLog -LogBox $ui.LogBox -Message ("Could not read the current settings: " + $Result.error)
            return
        }
        $d = $Result.data
        $state.Providers = @($d.providers)
        $state.Current = $d

        $ui.ProviderBox.Items.Clear()
        foreach ($p in $state.Providers) {
            $null = $ui.ProviderBox.Items.Add([string] $p.label)
        }
        $ui.ProviderBox.SelectedIndex = Select-SetupProvider -Providers $state.Providers -Current ([string] $d.current.ULTRON_PROVIDER)

        $ui.OllamaBox.Text = [string] $d.current.OLLAMA_HOST
        $ui.NameBox.Text = [string] $d.current.ULTRON_CREATOR
        $ui.CityBox.Text = [string] $d.current.ULTRON_HOME_CITY

        $local = [string] $d.current.OMNIROUTE_LOCAL_FALLBACK
        if (-not $local) { $local = [string] $d.defaults.local_model }
        $ui.LocalModelBox.Items.Clear()
        $null = $ui.LocalModelBox.Items.Add($local)
        $ui.LocalModelBox.Text = $local

        Refresh-SetupProviderFields
    }

    # Everything that depends on the selected provider: the model list, the key
    # hint, and whether the key box is worth filling in.
    function Refresh-SetupProviderFields {
        $d = $state.Current
        if (-not $d) { return }
        $index = $ui.ProviderBox.SelectedIndex
        if ($index -lt 0 -or $index -ge $state.Providers.Count) { return }
        $p = $state.Providers[$index]

        $choices = Get-SetupModelList -Choice $p `
            -SavedModel ([string] $d.current.ULTRON_BRAIN_MODEL) `
            -SavedProvider ([string] $d.current.ULTRON_PROVIDER)
        $ui.ModelBox.Items.Clear()
        foreach ($m in $choices.Items) { $null = $ui.ModelBox.Items.Add([string] $m) }
        $ui.ModelBox.Text = [string] $choices.Selected

        $address = Get-SetupApiBase -Choice $p `
            -SavedBase ([string] $d.current.ULTRON_API_BASE) `
            -SavedProvider ([string] $d.current.ULTRON_PROVIDER)
        $ui.ApiBaseBox.Text = [string] $address.Text
        $ui.ApiBaseBox.IsReadOnly = [bool] $address.IsReadOnly

        $keyName = [string] $p.key_name
        $isSet = $false
        if ($keyName) { $isSet = [bool] $d.key_set.$keyName }
        $masked = ''
        if ($keyName) { $masked = [string] $d.keys.$keyName }
        $ui.KeyState.Text = Get-KeyStateText -KeyName $keyName -IsSet $isSet -Masked $masked
        $ui.KeyBox.IsEnabled = [bool] $keyName
        $ui.CheckButton.IsEnabled = [bool] $p.check
    }

    # -- the two buttons that talk to the network ---------------------------

    function Complete-KeyCheck {
        param([string] $Provider, [string] $ApiKey)
        $payload = New-SetupPayload -Values @{
            ProviderBox = $Provider
            KeyBox      = $ApiKey
            ApiBaseBox  = [string] $ui.ApiBaseBox.Text
        }
        $checked = Invoke-SetupUi -SrcDir $SrcDir -Python $Python -Command 'check' -Payload $payload
        if (-not $checked.ok) {
            Add-SetupLog -LogBox $ui.LogBox -Message ("Key check failed: " + $checked.error)
            return
        }
        Add-SetupLog -LogBox $ui.LogBox -Message ("Key: " + $checked.data.reason)

        $listed = Invoke-SetupUi -SrcDir $SrcDir -Python $Python -Command 'models' -Payload $payload
        if (-not $listed.ok) {
            Add-SetupLog -LogBox $ui.LogBox -Message ("Model list failed: " + $listed.error)
            return
        }
        $models = @($listed.data.models)
        if ($models.Count -gt 0) {
            $current = $ui.ModelBox.Text
            $ui.ModelBox.Items.Clear()
            foreach ($m in $models) { $null = $ui.ModelBox.Items.Add([string] $m) }
            if ($current) { $ui.ModelBox.Text = $current }
            else { $ui.ModelBox.Text = [string] $listed.data.default }
        }
        if ($listed.data.listed) {
            Add-SetupLog -LogBox $ui.LogBox -Message ("$($models.Count) models listed by the provider.")
        } else {
            Add-SetupLog -LogBox $ui.LogBox -Message 'The provider listed no models; the default is filled in and any name may be typed.'
        }
    }

    function Complete-OllamaLookup {
        param([string] $HostText)
        $found = Invoke-SetupUi -SrcDir $SrcDir -Python $Python -Command 'ollama' -Payload (ConvertTo-Json -Compress -InputObject @{ host = $HostText })
        if (-not $found.ok) {
            Add-SetupLog -LogBox $ui.LogBox -Message ("Ollama lookup failed: " + $found.error)
            return
        }
        if (-not $found.data.reachable) {
            Add-SetupLog -LogBox $ui.LogBox -Message ("Nothing answered at " + $found.data.url + " - leave it blank for a local Ollama, or start it and try again.")
            return
        }
        $current = $ui.LocalModelBox.Text
        $ui.LocalModelBox.Items.Clear()
        foreach ($m in @($found.data.models)) { $null = $ui.LocalModelBox.Items.Add([string] $m) }
        if ($current) { $ui.LocalModelBox.Text = $current }
        Add-SetupLog -LogBox $ui.LogBox -Message ("$(@($found.data.models).Count) models at " + $found.data.url + ".")
    }

    function Complete-Save {
        $values = @{}
        foreach ($control in $fields.Keys) {
            # A PasswordBox has no Text: the password is only ever in .Password.
            if ($control -eq 'KeyBox') {
                $values[$control] = [string] $ui[$control].Password
            } else {
                $values[$control] = [string] $ui[$control].Text
            }
        }
        # The provider box holds a label; the provider itself is the tag.
        $index = $ui.ProviderBox.SelectedIndex
        if ($index -ge 0 -and $index -lt $state.Providers.Count) {
            $values['ProviderBox'] = [string] $state.Providers[$index].provider
        }
        $payload = New-SetupPayload -Values $values
        $saved = Invoke-SetupUi -SrcDir $SrcDir -Python $Python -Command 'apply' -Payload $payload
        if (-not $saved.ok) {
            Add-SetupLog -LogBox $ui.LogBox -Message ("Not saved: " + $saved.error)
            return $false
        }
        Add-SetupLog -LogBox $ui.LogBox -Message ("Saved to " + $saved.data.saved + ". Restart Ultron to use it.")
        foreach ($w in @($saved.data.warnings)) {
            if ($w) { Add-SetupLog -LogBox $ui.LogBox -Message ("Note: " + $w) }
        }
        return $true
    }

    # -- wiring -------------------------------------------------------------

    $ui.ProviderBox.Add_SelectionChanged({
            try { Refresh-SetupProviderFields } catch {
                Add-SetupLog -LogBox $ui.LogBox -Message ("Could not switch provider: " + $_.Exception.Message)
            }
        })

    $ui.CheckButton.Add_Click({
            $index = $ui.ProviderBox.SelectedIndex
            if ($index -lt 0 -or $index -ge $state.Providers.Count) { return }
            $p = $state.Providers[$index]
            $key = $ui.KeyBox.Password
            if (-not $key) {
                # The stored key is never read back out of the file to check
                # it: that would make the window a way to read secrets.
                Add-SetupLog -LogBox $ui.LogBox -Message 'Type the new key first; a stored key is never sent back to be checked.'
                return
            }
            Complete-KeyCheck -Provider ([string] $p.provider) -ApiKey $key
        })

    $ui.OllamaButton.Add_Click({
            Complete-OllamaLookup -HostText $ui.OllamaBox.Text
        })

    # Save sits in the title bar's place: the window has exactly one button
    # that changes anything, and a Close button next to it to walk away.
    $grid = $window.Content
    $buttons = New-Object System.Windows.Controls.StackPanel
    $buttons.Orientation = 'Horizontal'
    $buttons.HorizontalAlignment = 'Right'
    $buttons.Margin = '0,8,0,0'

    $saveButton = New-Object System.Windows.Controls.Button
    $saveButton.Content = 'Save'
    $saveButton.Width = 96
    $saveButton.Margin = '0,0,8,0'
    $saveButton.IsDefault = $true
    $saveButton.Add_Click({
            if (Complete-Save) { $window.Close() }
        })

    $closeButton = New-Object System.Windows.Controls.Button
    $closeButton.Content = 'Close'
    $closeButton.Width = 96
    $closeButton.IsCancel = $true
    $closeButton.Add_Click({ $window.Close() })

    $null = $buttons.Children.Add($saveButton)
    $null = $buttons.Children.Add($closeButton)

    # One more grid row for the buttons, under the log pane.
    $row = New-Object System.Windows.Controls.RowDefinition
    $row.Height = [System.Windows.GridLength]::Auto
    $grid.RowDefinitions.Add($row)
    [System.Windows.Controls.Grid]::SetRow($buttons, $grid.RowDefinitions.Count - 1)
    $null = $grid.Children.Add($buttons)

    $shown = Invoke-SetupUi -SrcDir $SrcDir -Python $Python -Command 'describe'
    Complete-SetupLoad -Result $shown

    $null = $window.ShowDialog()
}

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if (-not $SrcDir) {
    if ($PSScriptRoot) {
        $SrcDir = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
    } else {
        throw '-SrcDir is required when this script is piped into a shell rather than run from a file.'
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $SrcDir 'src\ultron\setup_ui.py'))) {
    throw "No Ultron checkout at $SrcDir (expected src\ultron\setup_ui.py). Pass -SrcDir."
}

if ($Describe) {
    # The window's own content, without a window: used by the installer's
    # dry runs and by the tests on a machine with no desktop.
    $d = Invoke-SetupUi -SrcDir $SrcDir -Python $Python -Command 'describe'
    if (-not $d.ok) { Write-Output $d.error; exit 1 }
    Write-Output ($d.data | ConvertTo-Json -Depth 6)
    exit 0
}

if ([System.Threading.Thread]::CurrentThread.ApartmentState -ne 'STA') {
    Write-Error 'The settings window needs single-threaded apartment mode. Start it with: powershell -STA -File setup-gui.ps1'
    exit 2
}

Show-SetupWindow -SrcDir $SrcDir -Python $Python
exit 0

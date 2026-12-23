[CmdletBinding()]
param(
    [ValidateSet("install", "upgrade", "uninstall", "status")]
    [string]$Action = "status",
    [string]$CodexHome
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$scriptRoot = (Resolve-Path -LiteralPath (Join-Path $repoRoot "packaging/plugin")).Path
$marketplaceName = "pscad-light"
$pluginId = "pscad-light@$marketplaceName"

function Normalize-Path([string]$Path) {
    $full = [IO.Path]::GetFullPath($Path)
    if ($full.StartsWith("\\?\", [StringComparison]::OrdinalIgnoreCase)) {
        return $full.Substring(4)
    }
    return $full
}

function Invoke-CodexJson([string[]]$Arguments) {
    $lines = & $script:codex @Arguments 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "codex $($Arguments -join ' ') failed with exit code $LASTEXITCODE"
    }
    $text = ($lines -join "`n").Trim()
    if (-not $text) {
        return $null
    }
    return $text | ConvertFrom-Json
}

function Invoke-CodexDeliveryCheck {
    $python = (Get-Command python.exe -ErrorAction Stop).Source
    & $python -B (Join-Path $repoRoot "tools/plugin_delivery.py") --check | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "plugin delivery check failed"
    }
    & $python -B -c "import mcp" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "python.exe cannot import mcp; install the local PSCAD Light [mcp] dependency before registering the plugin"
    }
}

function Read-Manifest {
    return Get-Content -Raw -Encoding UTF8 (Join-Path $scriptRoot "plugin.json") | ConvertFrom-Json
}

function Read-Marketplace([object]$Marketplaces) {
    return @($Marketplaces) | Where-Object { $_.name -eq $marketplaceName } | Select-Object -First 1
}

function Read-Plugin([object]$Plugins) {
    return @($Plugins) | Where-Object { $_.pluginId -eq $pluginId } | Select-Object -First 1
}

function Assert-Marketplace([object]$Current) {
    $entry = Read-Marketplace $Current.marketplaces
    if ($null -eq $entry) {
        return $null
    }
    $actual = Normalize-Path $entry.root
    $expected = Normalize-Path $scriptRoot
    if ($actual -ne $expected) {
        throw "marketplace conflict: $marketplaceName already points to $($entry.root)"
    }
    return $entry
}

function Read-State {
    $marketplaces = Invoke-CodexJson @("plugin", "marketplace", "list", "--json")
    $marketplace = Read-Marketplace $marketplaces.marketplaces
    if ($null -eq $marketplace) {
        $plugins = [pscustomobject]@{ installed = @(); available = @() }
    }
    else {
        $plugins = Invoke-CodexJson @("plugin", "list", "--marketplace", $marketplaceName, "--available", "--json")
    }
    [pscustomobject]@{
        marketplaces = $marketplaces
        plugins = $plugins
        marketplace = $marketplace
        plugin = Read-Plugin (@($plugins.installed) + @($plugins.available))
    }
}

function Ensure-Marketplace([object]$State) {
    if ($null -eq (Assert-Marketplace $State.marketplaces)) {
        Invoke-CodexJson @("plugin", "marketplace", "add", $scriptRoot, "--json") | Out-Null
    }
}

function Ensure-Installed([object]$State, [bool]$RequireExisting) {
    $manifest = Read-Manifest
    $plugin = Read-Plugin (@($State.plugins.installed) + @($State.plugins.available))
    if ($RequireExisting -and ($null -eq $plugin -or -not $plugin.installed)) {
        throw "cannot upgrade because $pluginId is not installed"
    }
    if ($null -eq $plugin -or -not $plugin.installed -or $plugin.version -ne $manifest.version) {
        Invoke-CodexJson @("plugin", "add", $pluginId, "--json") | Out-Null
    }
    $after = Read-State
    if ($null -eq $after.plugin -or -not $after.plugin.installed -or $after.plugin.version -ne $manifest.version) {
        throw "plugin was not installed at expected version $($manifest.version)"
    }
}

function Install-Plugin([bool]$Upgrade) {
    Ensure-Marketplace $script:state
    Ensure-Installed $script:state $Upgrade
    Write-Output "installed $pluginId version $((Read-Manifest).version) in $env:CODEX_HOME"
}

function Uninstall-Plugin {
    $state = Read-State
    $marketplace = Assert-Marketplace $state.marketplaces
    $plugin = Read-Plugin (@($state.plugins.installed) + @($state.plugins.available))
    if ($null -ne $plugin -and $plugin.installed) {
        Invoke-CodexJson @("plugin", "remove", $pluginId, "--json") | Out-Null
    }
    if ($null -ne $marketplace) {
        Invoke-CodexJson @("plugin", "marketplace", "remove", $marketplaceName, "--json") | Out-Null
    }
    $after = Read-State
    if ($null -ne (Read-Marketplace $after.marketplaces.marketplaces) -or
        $null -ne (Read-Plugin (@($after.plugins.installed) + @($after.plugins.available)))) {
        throw "uninstall verification failed"
    }
    Write-Output "uninstalled $pluginId from $env:CODEX_HOME"
}

function Show-Status {
    $state = Read-State
    [pscustomobject]@{
        codexHome = $env:CODEX_HOME
        pluginRoot = $scriptRoot
        marketplace = $state.marketplace
        plugin = $state.plugin
        skillSha256 = (Get-FileHash -Algorithm SHA256 (Join-Path $scriptRoot "skills/pscad-sdk-edit/SKILL.md")).Hash
    } | ConvertTo-Json -Depth 10
}

try {
    if ([string]::IsNullOrWhiteSpace($CodexHome)) {
        throw "-CodexHome is required so the target Codex environment is explicit"
    }
    $codexPath = (Get-Command codex -ErrorAction Stop).Source
    $selectedHome = [IO.Path]::GetFullPath($CodexHome)
    New-Item -ItemType Directory -Path $selectedHome -Force | Out-Null
    $oldHome = $env:CODEX_HOME
    $env:CODEX_HOME = $selectedHome
    try {
        Invoke-CodexDeliveryCheck
        $script:codex = $codexPath
        $script:state = Read-State
        switch ($Action) {
            "install" { Install-Plugin $false }
            "upgrade" { Install-Plugin $true }
            "uninstall" { Uninstall-Plugin }
            "status" { Show-Status }
        }
    }
    finally {
        $env:CODEX_HOME = $oldHome
    }
}
catch {
    Write-Error $_.Exception.Message
    exit 1
}

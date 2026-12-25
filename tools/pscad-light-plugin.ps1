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
    & $python -B (Join-Path $repoRoot "tools/plugin_delivery.py") --sync | Out-Host
    if ($LASTEXITCODE -ne 0) {
        throw "plugin delivery check failed"
    }
    & $python -B -c "import mcp" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "python.exe cannot import mcp; install pscad-light (or 'mcp>=2.3,<3') before registering the plugin"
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

function Get-ReviewCommand([string]$Version) {
    return Join-Path $env:CODEX_HOME "plugins/cache/$marketplaceName/$marketplaceName/$Version/bin/serve.cmd"
}

function Test-ReviewSettings {
    # The CLI omits some custom options (e.g. required) from its MCP JSON.
    # Only manage the two plain tables written by our "mcp add" command.
    $config = Join-Path $env:CODEX_HOME "config.toml"
    if (-not (Test-Path -LiteralPath $config -PathType Leaf)) { return $false }
    $inReview = $false
    $keys = foreach ($line in Get-Content -LiteralPath $config -Encoding UTF8) {
        $text = $line.Trim()
        if ($text.StartsWith("[")) { $inReview = $text -cmatch '^\[mcp_servers\.review[.\]]' }
        if ($inReview -and $text) { ($text -split '\s*=', 2)[0] }
    }
    return ($keys -join " ") -ceq "[mcp_servers.review] command [mcp_servers.review.env] PSCAD_LIGHT_REVIEW_VERSION"
}

function Read-Review([object]$Plugin) {
    $server = Invoke-CodexJson @("mcp", "list", "--json") | Where-Object { $_.name -ceq "review" }
    if (-not $server) { return "missing" }
    $t = $server.transport
    $version = $t.env.PSCAD_LIGHT_REVIEW_VERSION
    if (-not $version) {
        # The native plugin also exposes review. Never adopt a user entry with the same command.
        if ($Plugin.installed -and $t.command -eq (Get-ReviewCommand $Plugin.version) -and
            $t.cwd -and $t.cwd -eq $t.env.PLUGIN_ROOT) {
            $ordinary = Invoke-CodexJson @("--disable", "plugins", "mcp", "list", "--json")
            if ("review" -cnotin @($ordinary.name)) { return "plugin-only" }
        }
        return "conflict"
    }
    if ($version -notmatch '^[0-9][\w.-]*$' -or $t.type -ne "stdio" -or
        $t.command -ne (Get-ReviewCommand $version) -or $t.args.Count -or $t.cwd -or
        $t.env_vars.Count -or @($t.env.PSObject.Properties).Count -ne 1 -or
        -not $server.enabled -or -not (Test-ReviewSettings)) { return "conflict" }
    if ($Plugin.installed -and $Plugin.enabled -and $Plugin.version -eq $version -and
        (Test-Path -LiteralPath $t.command -PathType Leaf)) { return "ready" }
    return "stale"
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
    $plugin = Read-Plugin (@($plugins.installed) + @($plugins.available))
    [pscustomobject]@{
        marketplaces = $marketplaces
        marketplace = $marketplace
        plugin = $plugin
        review = Read-Review $plugin
    }
}

function Ensure-Marketplace([object]$State) {
    if ($null -eq (Assert-Marketplace $State.marketplaces)) {
        Invoke-CodexJson @("plugin", "marketplace", "add", $scriptRoot, "--json") | Out-Null
    }
}

function Ensure-Installed([object]$State, [bool]$RequireExisting) {
    $manifest = Read-Manifest
    $plugin = $State.plugin
    if ($RequireExisting -and ($null -eq $plugin -or -not $plugin.installed)) {
        throw "cannot upgrade because $pluginId is not installed"
    }
    if ($null -eq $plugin -or -not $plugin.installed -or $plugin.version -ne $manifest.version) {
        Invoke-CodexJson @("plugin", "add", $pluginId, "--json") | Out-Null
    }
    else {
        Write-Warning "Same version already installed. Local generation did not refresh the installed cache."
    }
    $after = Read-State
    if (-not $after.plugin.installed -or -not $after.plugin.enabled -or $after.plugin.version -ne $manifest.version) {
        throw "plugin not installed and enabled at expected version $($manifest.version)"
    }
    if ($after.review -eq "conflict") { throw "review registration conflict; existing service preserved" }
    $command = Get-ReviewCommand $after.plugin.version
    $cache = Split-Path (Split-Path $command)
    foreach ($file in Get-ChildItem -LiteralPath $scriptRoot -File -Recurse -Force -Exclude *.pyc) {
        $relative = $file.FullName.Substring($scriptRoot.Length + 1)
        if (-not (Test-Path -LiteralPath (Join-Path $cache $relative) -PathType Leaf)) {
            throw "incomplete plugin cache ($relative); uninstall and install again"
        }
    }
    if ($after.review -ne "ready") {
        & $script:codex mcp add review --env "PSCAD_LIGHT_REVIEW_VERSION=$($manifest.version)" -- $command | Out-Null
        if ($LASTEXITCODE -ne 0 -or (Read-Review $after.plugin) -ne "ready") {
            throw "review registration failed; inspect status before retrying install or uninstall"
        }
    }
}

function Install-Plugin([bool]$Upgrade) {
    Ensure-Marketplace $script:state
    Ensure-Installed $script:state $Upgrade
    Write-Output "installed $pluginId version $((Read-Manifest).version) in $env:CODEX_HOME"
}

function Uninstall-Plugin {
    $state = $script:state
    $marketplace = Assert-Marketplace $state.marketplaces
    if ($state.review -in @("ready", "stale")) {
        & $script:codex mcp remove review | Out-Null
        if ($LASTEXITCODE -ne 0 -or (Read-Review $state.plugin) -notin @("missing", "plugin-only")) {
            throw "review removal failed; retry uninstall after checking status"
        }
    }
    elseif ($state.review -eq "conflict") {
        Write-Warning "Existing or customized review service preserved. Check its command after plugin removal."
    }
    $plugin = $state.plugin
    if ($null -ne $plugin -and $plugin.installed) {
        Invoke-CodexJson @("plugin", "remove", $pluginId, "--json") | Out-Null
    }
    if ($null -ne $marketplace) {
        Invoke-CodexJson @("plugin", "marketplace", "remove", $marketplaceName, "--json") | Out-Null
    }
    $after = Read-State
    if ($after.marketplace -or $after.plugin.installed -or $after.review -in @("ready", "stale")) {
        throw "uninstall verification failed"
    }
    Write-Output "uninstalled $pluginId from $env:CODEX_HOME"
}

function Show-Status {
    $state = $script:state
    $skill = Join-Path $scriptRoot "skills/pscad-sdk-edit/SKILL.md"
    [pscustomobject]@{
        codexHome = $env:CODEX_HOME
        pluginRoot = $scriptRoot
        marketplace = $state.marketplace
        plugin = $state.plugin
        reviewRegistration = $state.review
        skillSha256 = if (Test-Path -LiteralPath $skill -PathType Leaf) { (Get-FileHash -LiteralPath $skill).Hash }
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
        $script:codex = $codexPath
        $script:state = Read-State
        if ($Action -in @("install", "upgrade")) {
            if ($state.review -eq "conflict") { throw "review registration conflict; existing service preserved" }
            Invoke-CodexDeliveryCheck
        }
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

# Windows x64. Does not install anything without explicit confirmation.
[CmdletBinding()]
param(
    [ValidateSet('opencode','opencode-legacy','codex','claude','cursor')]
    [string]$Client,
    [string]$Project = (Get-Location).Path,
    [string]$Executable = "$env:LOCALAPPDATA\Programs\InventCraft\InventCraft.exe",
    [switch]$Install
)
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
    if (-not $Install) {
        throw 'InventCraft was not found. Specify -Executable or use -Install after approval.'
    }
    $release = Invoke-RestMethod 'https://api.github.com/repos/Artis-98/inventcraft/releases/latest'
    $asset = @($release.assets | Where-Object { $_.name -match '^InventCraft-[0-9.]+-setup\.exe$' })
    if ($asset.Count -ne 1 -or $asset[0].digest -notmatch '^sha256:[0-9a-f]{64}$' -or
        $asset[0].browser_download_url -notlike 'https://github.com/Artis-98/inventcraft/releases/download/*') {
        throw 'Missing unique official installer or SHA-256 digest.'
    }
    $file = Join-Path ([IO.Path]::GetTempPath()) ("InventCraft-" + [guid]::NewGuid() + ".exe")
    try {
        Invoke-WebRequest $asset[0].browser_download_url -OutFile $file -UseBasicParsing
        if ("sha256:" + (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $asset[0].digest) {
            throw 'Installer digest mismatch.'
        }
        $proc = Start-Process -FilePath $file -ArgumentList '/CURRENTUSER','/VERYSILENT','/NORESTART','/SP-' -WindowStyle Hidden -PassThru -Wait
        if ($proc.ExitCode -ne 0) { throw "Installer exit code $($proc.ExitCode)" }
    } finally {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
}
if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { throw 'Check the InventCraft install path.' }
if ($Client) {
    $folder = (Get-Item -LiteralPath $Project).FullName
    & $Executable --mcp setup $Client $folder | Out-Host
    if ($LASTEXITCODE -ne 0) { throw 'Setup failed. Check this build supports setup and review the project config.' }
} else {
    Write-Output $Executable
}

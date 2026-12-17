param(
    [string]$Target = ""
)

$ErrorActionPreference = "Stop"
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$sourceRoot = [IO.Path]::GetFullPath((Join-Path $projectRoot "worlds"))
$sourcePrefix = $sourceRoot.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
$releaseRoot = [IO.Path]::GetFullPath((Join-Path $projectRoot "release"))
$targetRoot = if ($Target) {
    [IO.Path]::GetFullPath($Target)
} else {
    [IO.Path]::GetFullPath((Join-Path $releaseRoot "build_worlds_clean"))
}

$releasePrefix = $releaseRoot.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not $targetRoot.StartsWith($releasePrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Release world target must stay inside $releaseRoot"
}

if (Test-Path -LiteralPath $targetRoot) {
    Remove-Item -LiteralPath $targetRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $targetRoot -Force | Out-Null

$sessionSegment = "world_touhou" + [IO.Path]::DirectorySeparatorChar + "sessions" + [IO.Path]::DirectorySeparatorChar
Get-ChildItem -LiteralPath $sourceRoot -File -Recurse | ForEach-Object {
    if (-not $_.FullName.StartsWith($sourcePrefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Source file escaped worlds directory."
    }
    $relative = $_.FullName.Substring($sourcePrefix.Length)
    $parts = $relative -split '[/\\]'
    $isRuntimeFile = (
        $relative.StartsWith($sessionSegment, [StringComparison]::OrdinalIgnoreCase) -or
        $relative.StartsWith("world_touhou\wiki\", [StringComparison]::OrdinalIgnoreCase) -or
        $_.Name -eq "profile_codex.json" -or
        $_.Name -like "*.sqlite3*" -or
        ($parts -contains "__pycache__") -or
        ($parts | Where-Object { $_.StartsWith(".") }).Count -gt 0
    )
    if ($isRuntimeFile) {
        return
    }
    $destination = Join-Path $targetRoot $relative
    $destinationParent = Split-Path -Parent $destination
    New-Item -ItemType Directory -Path $destinationParent -Force | Out-Null
    Copy-Item -LiteralPath $_.FullName -Destination $destination -Force
}

New-Item -ItemType Directory -Path (Join-Path $targetRoot "world_touhou\sessions\characters") -Force | Out-Null
if (Test-Path -LiteralPath (Join-Path $sourceRoot "world_touhou\wiki\published.json")) {
    & python (Join-Path $PSScriptRoot "static-wiki.py") export --destination (Join-Path $targetRoot "world_touhou\wiki") | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "Static wiki release validation failed." }
}

$files = Get-ChildItem -LiteralPath $targetRoot -File -Recurse
$saveFiles = $files | Where-Object {
    $_.FullName -like "*\sessions\characters\*.json"
}
if ($saveFiles) {
    throw "Clean release worlds unexpectedly contain character saves."
}

[pscustomobject]@{
    status = "ok"
    target = $targetRoot
    files = $files.Count
    character_saves = 0
} | ConvertTo-Json

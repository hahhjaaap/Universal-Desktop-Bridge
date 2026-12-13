# Trusted, bundled convenience functions for the existing unsandboxed owner command lane.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
function Report($Value) { ConvertTo-Json -InputObject $Value -Depth 12 -Compress }
function Udb-Path([string]$Path) {
    if ($Path -notmatch '^[A-Za-z]:\\' -or $Path.Substring(2).Contains(':')) { throw 'Use an absolute local path without ADS' }
    $full = [IO.Path]::GetFullPath($Path)
    $cursor = $full
    while ($cursor) {
        if (Test-Path -LiteralPath $cursor) {
            if ((Get-Item -LiteralPath $cursor -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'Reparse points are not accepted by compact helpers'
            }
        }
        $parent = [IO.Path]::GetDirectoryName($cursor)
        if ($parent -eq $cursor) { break }
        $cursor = $parent
    }
    return $full
}
function Udb-Sha([string]$Path) {
    # Use the .NET streaming implementation: Get-FileHash depends on
    # PowerShell module discovery, which can be unavailable in Windows CI.
    $stream = [IO.File]::OpenRead((Udb-Path $Path))
    try {
        $algorithm = [Security.Cryptography.SHA256]::Create()
        try {
            return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant()
        } finally {
            $algorithm.Dispose()
        }
    } finally {
        $stream.Dispose()
    }
}
function Udb-Info([string]$Path) {
    $item = Get-Item -LiteralPath (Udb-Path $Path) -Force
    return [ordered]@{path=$item.FullName; directory=$item.PSIsContainer; bytes=$item.Length; modified=$item.LastWriteTimeUtc.ToString('o')}
}
function Udb-Json([string]$Path) {
    $file = Get-Item -LiteralPath (Udb-Path $Path)
    if ($file.PSIsContainer -or $file.Length -gt 8MB) { throw 'Expected JSON file <= 8 MiB' }
    return Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
}
function Set-UdbJson([string]$Path, $Value, [string]$Expected) {
    $full = Udb-Path $Path
    $existing = Test-Path -LiteralPath $full
    if ($existing) {
        if ($Expected -notmatch '^[a-fA-F0-9]{64}$' -or (Udb-Sha $full) -ne $Expected) { throw 'JSON changed; read and verify before editing' }
    } elseif ($Expected -cne 'NEW') { throw 'Use NEW for a new JSON file' }
    $text = ConvertTo-Json -InputObject $Value -Depth 32
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes($text)
    if ($bytes.Length -gt 8MB) { throw 'JSON exceeds 8 MiB' }
    $temp = Join-Path ([IO.Path]::GetDirectoryName($full)) ([guid]::NewGuid().ToString('N') + '.tmp')
    $backup = $temp + '.backup'
    try {
        [IO.File]::WriteAllBytes($temp, $bytes)
        if ($existing) {
            if ((Udb-Sha $full) -ne $Expected) { throw 'JSON changed while staging' }
            [IO.File]::Replace($temp, $full, $backup)
            Remove-Item -LiteralPath $backup -Force
        } else {
            [IO.File]::Move($temp, $full)
        }
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
    }
    return Udb-Sha $full
}
function Get-UdbDownload([string]$Url, [string]$Path, [string]$Sha256, [long]$Bytes) {
    $uri = [uri]$Url
    if (!$uri.IsAbsoluteUri -or $uri.Scheme -ne 'https' -or $uri.UserInfo -or $uri.Fragment -or $Sha256 -notmatch '^[a-fA-F0-9]{64}$' -or $Bytes -le 0) {
        throw 'Download requires HTTPS, exact SHA256 and positive byte count'
    }
    $full = Udb-Path $Path
    $part = Udb-Path ($full + '.part')
    if (Test-Path -LiteralPath $full) {
        if ((Get-Item -LiteralPath $full).Length -eq $Bytes -and (Udb-Sha $full) -eq $Sha256) {
            return [ordered]@{path=$full; bytes=$Bytes; verified=$true; reused=$true}
        }
        throw 'Destination exists with different contents; no overwrite'
    }
    $curl = Join-Path $env:SystemRoot 'System32\curl.exe'
    $stalls = 0
    while ($true) {
        $before = if (Test-Path -LiteralPath $part) { (Get-Item -LiteralPath $part).Length } else { 0 }
        if ($before -gt $Bytes) { throw 'Oversized partial; inspect locally' }
        if ($before -eq $Bytes) { break }
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($full))
        if ($drive.AvailableFreeSpace -lt ($Bytes - $before)) { throw 'Insufficient free disk space' }
        $oldPreference = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            & $curl --fail --location --proto '=https' --proto-redir '=https' --silent --show-error --connect-timeout 20 --speed-limit 1024 --speed-time 60 --max-time 480 --continue-at - --max-filesize $Bytes --output $part -- $Url
        } finally { $ErrorActionPreference = $oldPreference }
        $after = if (Test-Path -LiteralPath $part) { (Get-Item -LiteralPath $part).Length } else { 0 }
        if ($after -le $before) { $stalls++ } else { $stalls = 0 }
        if ($stalls -ge 5) { throw 'Download stalled; partial retained' }
        if ($after -lt $Bytes) { Start-Sleep -Seconds 2 }
    }
    if ((Get-Item -LiteralPath $part).Length -ne $Bytes -or (Udb-Sha $part) -ne $Sha256) { throw 'Integrity check failed; partial retained' }
    [IO.File]::Move($part, $full)
    return [ordered]@{path=$full; bytes=$Bytes; verified=$true; reused=$false}
}

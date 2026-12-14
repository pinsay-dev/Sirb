<#
Sirb installer for Windows (PowerShell 5.1 or 7): what install.sh does on macOS and Linux. Renders
adapters\<tool>\ into that tool's config folder (adapters\<tool>\.target) and puts the `sirb`, `company` and `agency`
commands in -BinDir (default ~\.local\bin, added to your user PATH): .cmd shims for PowerShell and cmd, and
sh scripts for Git Bash (the shell the AI tools use on Windows). Never replaces a file it did not install
unless -Force, which moves it to $SIRB_STATE_DIR\backups\<timestamp>\ first. Safe to run twice.

Usage (from the kit folder):
  powershell -ExecutionPolicy Bypass -File .\install.ps1                 every tool found, and the commands
  powershell -ExecutionPolicy Bypass -File .\install.ps1 claude codex    only these tools (add `bin` for the commands)
  ... -DryRun          show what would happen, change nothing
  ... -Uninstall       remove what this installer put there (others' files stay), and its PATH entry
  ... -Force           replace others' files (backed up first)
  ... -BinDir DIR      put the commands in DIR instead of ~\.local\bin
  ... -NoPathChange    do not touch the user PATH
  ... -Deps            also install requirements.txt (python -m pip install --user)
#>
[CmdletBinding()]
param(
  [Parameter(Position = 0, ValueFromRemainingArguments = $true)][string[]]$Tools,
  [switch]$DryRun,
  [switch]$Uninstall,
  [switch]$Force,
  [switch]$Deps,
  [switch]$NoPathChange,
  [string]$BinDir
)
$ErrorActionPreference = 'Stop'

$KitDir = (Resolve-Path -LiteralPath $PSScriptRoot).Path
$KitFwd = $KitDir -replace '\\', '/'
$UserHome = if ($env:USERPROFILE) { $env:USERPROFILE } else { $HOME }
$State = if ($env:SIRB_STATE_DIR) { $env:SIRB_STATE_DIR }
         elseif ($env:COMPANY_STATE_DIR) { $env:COMPANY_STATE_DIR }
         elseif (Test-Path -LiteralPath (Join-Path $UserHome '.config\sirb')) { Join-Path $UserHome '.config\sirb' }
         elseif (Test-Path -LiteralPath (Join-Path $UserHome '.config\company')) { Join-Path $UserHome '.config\company' }
         else { Join-Path $UserHome '.config\sirb' }
$Mark = 'installed by company install.sh'          # the adapters' own mark (shared with install.sh)
$ShimMark = 'installed by company install.ps1'
$AllTools = @('claude', 'opencode', 'agy', 'codex')
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$Utf8 = New-Object System.Text.UTF8Encoding $false
if (-not $BinDir) { $BinDir = Join-Path $UserHome '.local\bin' }
if ($BinDir.StartsWith('~')) { $BinDir = $UserHome + $BinDir.Substring(1) }
$BinDir = $BinDir.TrimEnd('\', '/')

foreach ($t in @($Tools)) {
  if ($t -and ($AllTools + @('bin')) -notcontains $t) {
    Write-Error "unknown tool $t (claude, opencode, agy, codex, bin)"; exit 1
  }
}
function Wanted($name) { return (-not $Tools) -or ($Tools -contains $name) }
function Act([string]$what, [scriptblock]$do) {
  if ($DryRun) { Write-Output "    [dry-run] $what" } else { & $do }
}
function Is-Link($path) {
  $i = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
  return $i -and ($i.Attributes -band [IO.FileAttributes]::ReparsePoint)
}
function Render($src) { return [IO.File]::ReadAllText($src, $Utf8).Replace('{{KIT}}', $KitFwd) }
function Write-Text($path, $text) { [IO.File]::WriteAllText($path, $text, $Utf8) }

if (-not $DryRun -and -not $Uninstall) { New-Item -ItemType Directory -Force -Path $State | Out-Null }

function Install-Tool($tool) {
  $adir = Join-Path $KitDir "adapters\$tool"
  $tfile = Join-Path $adir '.target'
  if (-not (Test-Path -LiteralPath $tfile)) { return }
  $target = ((Get-Content -LiteralPath $tfile -TotalCount 1) -replace "`r", '').Trim()
  if ($target.StartsWith('~')) { $target = $UserHome + $target.Substring(1) }
  $target = [IO.Path]::GetFullPath($target.Replace('/', '\')).TrimEnd('\')
  if (-not (Test-Path -LiteralPath $target -PathType Container)) {
    Write-Output "skip ${tool}: $target not found (tool not installed?)"; return
  }
  Write-Output "$tool -> $target"
  $files = Get-ChildItem -LiteralPath $adir -Recurse -File -Force |
    Where-Object { $_.Name -ne '.target' -and $_.Name -ne '.DS_Store' } | Sort-Object FullName
  foreach ($f in $files) {
    $rel = $f.FullName.Substring($adir.Length + 1)
    $dest = Join-Path $target $rel
    $linked = $false
    $d = Split-Path -Parent $dest
    while ($d -and $d.Length -gt $target.Length) {
      if (Is-Link $d) { $linked = $true; break }
      $d = Split-Path -Parent $d
    }
    if ($linked) { Write-Output "  skip    $rel (parent is a link, not ours)"; continue }
    $exists = Test-Path -LiteralPath $dest
    $ours = $exists -and -not (Is-Link $dest) -and ([IO.File]::ReadAllText($dest, $Utf8).Contains($Mark))
    if ($Uninstall) {
      if ($ours) { Act "remove $dest" { Remove-Item -LiteralPath $dest -Force }; Write-Output "  removed $rel" }
      continue
    }
    $text = Render $f.FullName
    if ($ours) {
      if ([IO.File]::ReadAllText($dest, $Utf8) -ceq $text) { Write-Output "  ok      $rel" }
      else { Act "write $dest" { Write-Text $dest $text }; Write-Output "  updated $rel" }
    } elseif ($exists) {
      if (-not $Force) { Write-Output "  skip    $rel (exists, not ours; -Force replaces it)"; continue }
      $bak = Join-Path $State "backups\$Stamp\$tool\$rel"
      try {
        Act "move $dest -> $bak" {
          New-Item -ItemType Directory -Force -Path (Split-Path -Parent $bak) | Out-Null
          Move-Item -LiteralPath $dest -Destination $bak
        }
      } catch { Write-Output "  error   $rel (backup failed; left as it was)"; continue }
      Write-Output "  backup  $rel"
      Act "write $dest" { Write-Text $dest $text }
    } else {
      Act "write $dest" {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) | Out-Null
        Write-Text $dest $text
      }
      Write-Output "  wrote   $rel"
    }
  }
}

function Find-Python {
  $cands = @()
  if (Get-Command py -ErrorAction SilentlyContinue) { $cands += , @('py', '-3') }
  $cands += , @('python')
  $cands += , @('python3')
  # the first Python 3.9+ that already has PyYAML; else the first Python 3.9+ (-Deps installs PyYAML into it)
  $first = $null
  foreach ($c in $cands) {
    if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
    $rest = @($c | Select-Object -Skip 1)
    try {
      $out = @(& $c[0] @rest -c 'import sys; print(sys.executable); print(sys.version_info >= (3, 9))' 2>$null)
    } catch { continue }
    if ($LASTEXITCODE -ne 0 -or $out.Count -lt 2 -or $out[-1].Trim() -ne 'True') { continue }
    $exe = $out[-2].Trim()   # the last two lines: a wrapper may print its own lines first
    if (-not $first) { $first = $exe }
    & $exe -c 'import yaml' 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { return $exe }
  }
  return $first
}

function User-Path-Key { return [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true) }
function Get-UserPath {
  $k = User-Path-Key
  try { return [string]$k.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames) }
  finally { $k.Close() }
}
function Set-UserPath($value) {
  $k = User-Path-Key
  try { $k.SetValue('Path', $value, [Microsoft.Win32.RegistryValueKind]::ExpandString) } finally { $k.Close() }
  # tell new windows the PATH changed (setting any user variable broadcasts WM_SETTINGCHANGE)
  [Environment]::SetEnvironmentVariable('SIRB_INSTALL_PATH_NOTICE', $null, 'User')
  [Environment]::SetEnvironmentVariable('COMPANY_INSTALL_PATH_NOTICE', $null, 'User')
}
function Same-Dir($a, $b) { return $a.TrimEnd('\', '/').ToLowerInvariant() -eq $b.TrimEnd('\', '/').ToLowerInvariant() }

function Install-Bin($py) {
  Write-Output "commands -> $BinDir"
  $marker = Join-Path $State 'install-path-added.txt'
  $bins = @(
    @{ Name = 'sirb';    Rel = 'company\bin\company' },
    @{ Name = 'company'; Rel = 'company\bin\company' },
    @{ Name = 'agency';  Rel = 'agency\bin\agency' }
  )
  foreach ($b in $bins) {
    $name = $b.Name
    $script = Join-Path $KitDir $b.Rel
    $shims = @{
      "$name.cmd" = "@echo off`r`nrem $ShimMark (kit: $KitFwd)`r`nsetlocal`r`nset PYTHONUTF8=1`r`n`"$py`" -X utf8 `"$script`" %*`r`nexit /b %ERRORLEVEL%`r`n"
      "$name"     = "#!/bin/sh`n# $ShimMark (kit: $KitFwd)`nPYTHONUTF8=1 exec `"$($py -replace '\\', '/')`" -X utf8 `"$($script -replace '\\', '/')`" `"`$@`"`n"
    }
    foreach ($file in @("$name.cmd", $name)) {
      $dest = Join-Path $BinDir $file
      $exists = Test-Path -LiteralPath $dest
      $ours = $exists -and ([IO.File]::ReadAllText($dest, $Utf8).Contains($ShimMark))
      if ($Uninstall) {
        if ($ours) { Act "remove $dest" { Remove-Item -LiteralPath $dest -Force }; Write-Output "  removed $file" }
        continue
      }
      if (-not $py) { Write-Output "  skip    $file (no Python 3.9+ found)"; continue }
      $text = $shims[$file]
      if ($ours -and ([IO.File]::ReadAllText($dest, $Utf8) -ceq $text)) { Write-Output "  ok      $file" }
      elseif ($ours) { Act "write $dest" { Write-Text $dest $text }; Write-Output "  updated $file" }
      elseif ($exists) { Write-Output "  skip    $file (exists, not ours: run $script with Python, or pass -BinDir)" }
      else {
        Act "write $dest" { New-Item -ItemType Directory -Force -Path $BinDir | Out-Null; Write-Text $dest $text }
        Write-Output "  wrote   $file"
      }
    }
  }
  if ($NoPathChange) { return }
  $parts = @((Get-UserPath) -split ';' | Where-Object { $_ })
  if ($Uninstall) {
    if (Test-Path -LiteralPath $marker) {
      $added = (Get-Content -LiteralPath $marker -TotalCount 1).Trim()
      $keep = @($parts | Where-Object { -not (Same-Dir $_ $added) })
      if ($keep.Count -ne $parts.Count) {
        Act "remove $added from the user PATH" { Set-UserPath ($keep -join ';') }
        Write-Output "  path    removed $added from your user PATH"
      }
      Act "remove $marker" { Remove-Item -LiteralPath $marker -Force }
    }
    return
  }
  if (@($parts | Where-Object { Same-Dir $_ $BinDir }).Count -eq 0) {
    Act "add $BinDir to the user PATH" {
      Set-UserPath ((@($parts) + @($BinDir)) -join ';')
      Write-Text $marker "$BinDir`n"
    }
    Write-Output "  path    added $BinDir to your user PATH: open a new PowerShell window, then run: sirb where"
  } else {
    Write-Output "  path    ok ($BinDir is on your user PATH)"
  }
  if (-not (($env:Path -split ';') | Where-Object { $_ -and (Same-Dir $_ $BinDir) })) { $env:Path = "$env:Path;$BinDir" }
}

foreach ($t in $AllTools) { if (Wanted $t) { Install-Tool $t } }
$py = Find-Python
if (Wanted 'bin') { Install-Bin $py }

if (-not $Uninstall) {
  if (-not $py) {
    Write-Output '  note    sirb needs Python 3.9 or newer: https://www.python.org/downloads/windows/ (tick "Add python.exe to PATH"), then run this again'
  } else {
    & $py -c 'import yaml' 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
      $req = Join-Path $KitDir 'requirements.txt'
      if ($Deps) {
        Act "$py -m pip install --user -r $req" { & $py -m pip install --user -r $req }
        if (-not $DryRun -and $LASTEXITCODE -ne 0) { Write-Output "  hint    pip failed; try: `"$py`" -m pip install --user -r `"$req`"" }
      } else {
        Write-Output "  note    sirb needs PyYAML: `"$py`" -m pip install --user -r `"$req`" (or .\install.ps1 -Deps)"
      }
    }
  }
  if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Output '  note    sirb needs git: https://git-scm.com/download/win (it also brings Git Bash, which the AI tools use)'
  }
}

Write-Output "kit: $KitDir - state: $State"
exit 0

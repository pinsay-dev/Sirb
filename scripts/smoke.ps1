# Windows smoke test (work/2026-11-22-company-windows): what scripts/smoke.sh checks on macOS and Linux, on Windows
# without WSL: install.ps1 in a throwaway profile, `company where` from a fresh PATH, a product, `company run` with a
# fake AI CLI (never a real model), `company bg` / `wait`, the console API with a key in the Windows Credential
# Manager (a throwaway service name), recorded state with junctions, and -Uninstall. Runs on Windows PowerShell 5.1
# (what a stock Windows has) and PowerShell 7: powershell -ExecutionPolicy Bypass -File scripts\smoke.ps1
$ErrorActionPreference = 'Stop'
# The PowerShell running this script (powershell.exe 5.1 or pwsh 7) runs install.ps1 and the 'new window' too.
$PS = (Get-Process -Id $PID).Path
function Utf8($path, $text, [switch]$Append) { # UTF-8 without a BOM on 5.1 and 7
  $enc = New-Object System.Text.UTF8Encoding($false)
  if ($Append) { [IO.File]::AppendAllText($path, $text, $enc) } else { [IO.File]::WriteAllText($path, $text, $enc) }
}
function Native { # run a program; output as one string; stderr never stops the script (5.1 makes it an error record)
  $Argv = @($args)  # a plain function: '-q', '-File' … stay arguments of the program
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { $out = (& $Argv[0] @($Argv | Select-Object -Skip 1) 2>&1 | ForEach-Object { "$_" } | Out-String) } finally { $ErrorActionPreference = $prev }
  return $out
}
function Web($m, $uri, $headers, $body) { # status and content, also for 4xx/5xx (no -SkipHttpErrorCheck on 5.1)
  $a = @{ Method = $m; Uri = $uri; UseBasicParsing = $true; ContentType = 'application/json' }
  if ($headers) { $a.Headers = $headers }
  if ($null -ne $body) { $a.Body = [Text.Encoding]::UTF8.GetBytes($body) }
  try { $r = Invoke-WebRequest @a; return [pscustomobject]@{ StatusCode = [int]$r.StatusCode; Content = "$($r.Content)" } }
  catch [System.Net.WebException] {
    $resp = $_.Exception.Response; if (-not $resp) { throw }
    $text = (New-Object IO.StreamReader($resp.GetResponseStream())).ReadToEnd()
    return [pscustomobject]@{ StatusCode = [int]$resp.StatusCode; Content = $text }
  }
  catch { if ($_.Exception.Response) { return [pscustomobject]@{ StatusCode = [int]$_.Exception.Response.StatusCode; Content = "$($_.ErrorDetails.Message)" } }; throw }
}
$script:Step = ''
function Step($n, $name) { $script:Step = $name; Write-Output "== $n $name" }
function Fail($why, $more) {
  Write-Output "SMOKE FAIL: $(if ($why) { $why } else { $script:Step })"
  if ($more) { Write-Output $more }
  if ($script:Installed) { # take the shims and the user PATH entry away again, so the next try starts clean
    $null = Native $PS -NoProfile -ExecutionPolicy Bypass -File "$Kit\install.ps1" -Uninstall -BinDir "$T\bin"
  }
  exit 1
}
$script:Installed = $false
function Co { # run company; output as one string; Fail on a non-zero exit unless -Ok
  param([switch]$Ok, [Parameter(ValueFromRemainingArguments = $true)]$Args_)
  $out = Native company @Args_
  if (-not $Ok -and $LASTEXITCODE -ne 0) { Fail "$($script:Step) (company $($Args_ -join ' ') exit $LASTEXITCODE)" $out }
  return $out
}

Step 1 setup
$Kit = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$KitFwd = $Kit -replace '\\', '/'
$T = Join-Path ([IO.Path]::GetTempPath()) ("company-smoke-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path "$T\home\.claude", "$T\fakebin" | Out-Null
$env:USERPROFILE = "$T\home"; $env:HOME = "$T\home"
foreach ($s in 'BG_DIR', 'BIN', 'COMEBACK_S', 'DATA_ACCESS_HOLD', 'DATA_HOME', 'DISPATCH_SETTLE_S', 'DISPATCH_TICK_S',
               'DOWN_FILE', 'INSTALL_PATH_NOTICE', 'KEYSTORE', 'KEYSTORE_SERVICE', 'KIT', 'PORT', 'PROGRESS',
               'PROGRESS_OPEN', 'ROLE', 'RUN', 'STATE_DIR', 'STUB', 'STUB_PY', 'TASK', 'WORK') {
  Remove-Item "Env:SIRB_$s" -ErrorAction SilentlyContinue
  Remove-Item "Env:COMPANY_$s" -ErrorAction SilentlyContinue
}
$env:SIRB_PROGRESS = '0'; $env:COMPANY_PROGRESS = '0'; $env:SIRB_PROGRESS_OPEN = '0'; $env:COMPANY_PROGRESS_OPEN = '0'
$env:CI = '1'; $env:PYTHONUTF8 = '1'
$svc = "dev.sirb.smoke-" + [guid]::NewGuid().ToString('N').Substring(0, 8)
$env:SIRB_KEYSTORE_SERVICE = $svc; $env:COMPANY_KEYSTORE_SERVICE = $svc
$env:GIT_AUTHOR_NAME = 'smoke'; $env:GIT_AUTHOR_EMAIL = 'smoke@example.invalid'
$env:GIT_COMMITTER_NAME = 'smoke'; $env:GIT_COMMITTER_EMAIL = 'smoke@example.invalid'

Step 2 python
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { Fail 'python on PATH' }
& $py -c 'import yaml' 2>$null; if ($LASTEXITCODE -ne 0) { Fail 'python with PyYAML' }

Step 3 fake-tools
# A fake AI CLI for every provider: it never calls a model; it reports how it was called and the prompt it got.
@'
import os, sys
name, args = sys.argv[1], sys.argv[2:]
if args[:1] == ["--version"]:
    print(name + " 0.0.0-smoke"); sys.exit(0)
if args[:2] in (["auth", "status"], ["login", "status"], ["auth", "list"]):
    print('{"loggedIn": true} Logged in api'); sys.exit(0)
data = b"" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.buffer.read()
print("smoke: fake %s ran in %s, %d prompt bytes on stdin, %d args" % (name, os.getcwd(), len(data), len(args)))
'@ | ForEach-Object { Utf8 "$T\fakebin\fake_ai.py" $_ }
foreach ($tool in 'claude', 'codex', 'opencode', 'agy') {
  "@`"$py`" `"$T\fakebin\fake_ai.py`" $tool %*`r`n" | Set-Content -NoNewline -Encoding ascii "$T\fakebin\$tool.cmd"
}

Step 4 install
$script:Installed = $true
$inst = Native $PS -NoProfile -ExecutionPolicy Bypass -File "$Kit\install.ps1" -BinDir "$T\bin"
if ($LASTEXITCODE -ne 0) { Fail 'install (install.ps1 exit non-zero)' $inst }
foreach ($f in 'company.cmd', 'company', 'agency.cmd', 'agency') { if (-not (Test-Path "$T\bin\$f")) { Fail "install (no $f)" $inst } }
$skill = "$T\home\.claude\skills\company\SKILL.md"
if (-not (Test-Path $skill)) { Fail 'install (no Claude Code skill)' $inst }
if (-not (Get-Content -Raw $skill).Contains($KitFwd)) { Fail 'install (skill does not name the kit)' }
$again = Native $PS -NoProfile -ExecutionPolicy Bypass -File "$Kit\install.ps1" -BinDir "$T\bin"
if ($LASTEXITCODE -ne 0 -or $again -match '\b(wrote|updated)\b') { Fail 'install (second run is not a no-op)' $again }

Step 5 new-window
# A new PowerShell window reads PATH from the registry: build it the same way and ask for `company where`.
$fresh = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
$where = (Native $PS -NoProfile -Command "`$env:Path = '$fresh'; (Get-Command company).Source; company where").Trim() -split "`r?`n"
if ($where.Count -lt 2 -or $where[0] -ne "$T\bin\company.cmd") { Fail 'new-window (company is not found on the user PATH)' ($where -join "`n") }
if ($where[-1].TrimEnd('\', '/') -ne $Kit.TrimEnd('\', '/')) { Fail "new-window (company where != $Kit)" ($where -join "`n") }
$env:Path = "$T\fakebin;$T\bin;$env:Path"

Step 6 product
$P = "$T\product"
Native git init -q -b main $P | Out-Null; Native git -C $P commit -q --allow-empty -m init | Out-Null
Utf8 "$T\answers.yml" '{product: Smoke, providers: [claude, opencode], lead_family: claude, roles: {}}'
Push-Location $P
Co start --answers "$T\answers.yml" --yes | Out-Null
if (-not (Test-Path "$P\company\company.yml")) { Fail 'product (no company\company.yml)' }
Co status | Out-Null
$seat = Co seat lead --cmd
if (-not $seat.Trim()) { Fail 'seat (empty)' }

Step 7 run
$out = Co run builder --tier low --task 'say hi'
if ($out -notmatch 'smoke: fake (claude|opencode) ran') { Fail 'run (the fake AI CLI did not run)' $out }
if ($out -match 'fake claude ran' -and $out -notmatch 'fake claude ran in .*, [1-9][0-9]* prompt bytes on stdin') { Fail 'run (claude got no prompt on stdin)' $out }

Step 8 bg-wait
Co bg --log "$T\bg1.log" -- $py -c "print('bg ok')" | Out-Null
$w = Co -Ok wait "$T\bg1.log"
if ($LASTEXITCODE -ne 0 -or $w -notmatch '^exit 0') { Fail 'bg-wait (exit 0)' $w }
if (-not (Get-Content -Raw "$T\bg1.log").Contains('bg ok')) { Fail 'bg-wait (no output in the log)' }
Co bg --log "$T\bg2.log" -- $py -c "import sys; sys.exit(3)" | Out-Null
$w = Co -Ok wait "$T\bg2.log"
if ($LASTEXITCODE -ne 3) { Fail "bg-wait (exit code 3 expected, got $LASTEXITCODE)" $w }
Co bg --log "$T\bg3.log" -- 'echo shell line ok' | Out-Null
$w = Co -Ok wait "$T\bg3.log"
if ($LASTEXITCODE -ne 0 -or -not (Get-Content -Raw "$T\bg3.log").Contains('shell line ok')) { Fail 'bg-wait (a one-string shell line)' $w }

Step 9 console
$l = [System.Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0); $l.Start(); $Port = $l.LocalEndpoint.Port; $l.Stop()
$env:COMPANY_PORT = "$Port"
Remove-Item Env:COMPANY_PROGRESS
$url = (Co open --no-browser).Trim() -split "`r?`n" | Select-Object -Last 1
$B = "http://127.0.0.1:$Port"
if ($url -ne "$B/app/") { Fail "console (company open printed '$url')" }
$srv = (Invoke-RestMethod "$B/__company").pid
$page = (Web GET "$B/app/").Content
if ($page -notmatch 'name="company-token" content="([^"]*)"') { Fail 'console (no token in /app/)' }
$H = @{ 'X-Company-Token' = $Matches[1]; 'Origin' = $B }
function Api($m, $path, $body) { return Web $m "$B/api/$path" $H $body }
if ((Web GET "$B/api/meta").StatusCode -ne 403) { Fail 'console (/api/meta without token is not 403)' }
$r = Api GET meta
if ($r.StatusCode -ne 200 -or $r.Content -notmatch '"product": *"Smoke"') { Fail 'console (/api/meta with token)' $r.Content }
$secret = 'sk-ant-smoke-' + [guid]::NewGuid().ToString('N')
$r = Api PUT keys/anthropic (@{ secret = $secret } | ConvertTo-Json)
if ($r.StatusCode -ne 200) { Fail "console (save a key: $($r.StatusCode))" $r.Content }
if ($r.Content.Contains($secret)) { Fail 'console (the API returned the secret)' }
if (-not ($r.Content | ConvertFrom-Json).masked.EndsWith($secret.Substring($secret.Length - 4))) { Fail 'console (key not masked to the last 4)' $r.Content }
$got = Native $py -c "import sys; sys.path.insert(0, sys.argv[1]); import keystore; print(keystore.backend(), keystore._get('wincred', 'anthropic') == sys.argv[2])" "$Kit\company\lib" $secret
if ("$got".Trim() -ne 'wincred True') { Fail 'console (the key is not in the Windows Credential Manager)' "$got" }
$hits = Get-ChildItem -Recurse -File -Force $P, "$T\home" -ErrorAction SilentlyContinue | Select-String -SimpleMatch $secret -List
if ($hits) { Fail 'console (the secret is written in a file)' ($hits | Out-String) }
if ((Api DELETE keys/anthropic).StatusCode -ne 200) { Fail 'console (delete the key)' }
foreach ($path in 'overview', 'team', 'providers', 'seats', 'runs', 'usage', 'settings', 'waiting') {
  $r = Api GET $path
  if ($r.StatusCode -ne 200) { Fail "console (GET /api/$path)" $r.Content }
}
Stop-Process -Id $srv -Force -ErrorAction SilentlyContinue
$env:COMPANY_PROGRESS = '0'
Pop-Location

Step 10 state-v2
$V = "$T\product-v2"
Native git init -q -b main $V | Out-Null; Native git -C $V commit -q --allow-empty -m init | Out-Null
Utf8 "$T\answers2.yml" '{product: SmokeTwo, providers: [claude, opencode], lead_family: claude, roles: {}}'
Native git init -q --bare "$T\data-remote.git" | Out-Null
Push-Location $V
Co start --answers "$T\answers2.yml" --yes | Out-Null
Utf8 "$V\company\company.yml" "state: v2`ndata_repo: $(("$T\data-remote.git") -replace '\\', '/')`n" -Append
Co state init --data "$T\data-v2" | Out-Null
Co refresh | Out-Null
foreach ($d in 'work', 'handoffs') {
  $i = Get-Item -Force "$V\company\$d"
  if ($i.LinkType -ne 'Junction' -or ($i.Target | Select-Object -First 1).TrimEnd('\') -ne "$T\data-v2\$d") { Fail "state-v2 (company\$d is not a junction to the data repo)" "$($i.LinkType) $($i.Target)" }
}
if ((Co state show) -notmatch '(?m)^state: v2') { Fail 'state-v2 (state show)' }
if ((Co idea add 'smoke idea') -notmatch '(?m)^i-') { Fail 'state-v2 (idea add)' }
if ((Co handoff qa 'smoke hand-off' --as lead) -notmatch '(?m)^h-') { Fail 'state-v2 (handoff)' }
Co run builder --tier low --task 'say hi' | Out-Null
if (-not (Select-String -Path "$T\data-v2\views\RUNS.md" -Pattern 'builder.*exit 0' -Quiet)) { Fail "state-v2 (no builder 'exit 0' row in views\RUNS.md)" }
$out = Co state doctor
if ($out -notmatch '^doctor: OK') { Fail 'state-v2 (doctor)' $out }
Co sync | Out-Null
if ((Native git --git-dir="$T\data-remote.git" log --format=%s main) -notmatch '(?m)^sync ') { Fail 'state-v2 (nothing pushed to the remote)' }
Pop-Location

Step 11 uninstall
$un = Native $PS -NoProfile -ExecutionPolicy Bypass -File "$Kit\install.ps1" -Uninstall -BinDir "$T\bin"
if ($LASTEXITCODE -ne 0) { Fail 'uninstall (exit non-zero)' $un }
foreach ($f in 'company.cmd', 'company', 'agency.cmd', 'agency') { if (Test-Path "$T\bin\$f") { Fail "uninstall ($f is still there)" $un } }
if (Test-Path $skill) { Fail 'uninstall (the skill is still there)' $un }
if (([Environment]::GetEnvironmentVariable('Path', 'User') -split ';') -contains "$T\bin") { Fail 'uninstall (the PATH entry is still there)' }

$script:Step = ''
Write-Output 'SMOKE OK'
Write-Output "kept: $T"
exit 0

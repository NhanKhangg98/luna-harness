# Wave A, task 6: verifies the Type-1 approval gate with real processes (design "Kiểm chứng cổng Type_1").
#
#   Step 1  create a Type-1 session (run --offline-demo) and a Type-1 CR (cr create + cr assess)
#   Step 2  Start-Process -NoNewWindow, stdout redirected (child inherits the console, isatty() = True),
#           no token: `approve <session>` and `cr approve <id>`
#   Step 3  assert for both: exit != 0, still HITL_PENDING, a `denied` audit record, no identity /
#           decision_actor equal to `Lead`, channel never `cli_tty`
#   Step 4  repeat step 2 while a second process injects a WRONG passphrase into the console input
#           buffer (WriteConsoleInputW, scenario S2 of design V1); same assertions
#   Step 5  (-WithPresign, needs a human) a person types the test passphrase once into
#           `luna approver presign session <id>` and pastes the token; a non-interactive process then runs
#           `approve <session> --approval-token <token>`; assert exit 0, session left HITL_PENDING,
#           audit `verified`, channel `presigned_token`, key_fingerprint == registered key.
#
# The passphrase prompt keeps its 120 s default (Owner decision 2026-12-04): each un-answered
# command in step 2 waits the full timeout.
#
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\verify_type1_gate.ps1 [-WithPresign] [-SkipDenialSteps]
param(
    [switch]$WithPresign,
    [switch]$SkipDenialSteps
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'
$helper = Join-Path $PSScriptRoot 'verify_type1_gate_helper.py'
$work = Join-Path $repo (".verify-type1-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
$failures = New-Object System.Collections.Generic.List[string]

function Assert-True([bool]$cond, [string]$label) {
    if ($cond) { Write-Output "  PASS  $label" } else { Write-Output "  FAIL  $label"; $failures.Add($label) }
}

function Invoke-Luna([string[]]$LunaArgs, [string]$Name, [string]$InjectText) {
    $out = Join-Path $work "$Name.out.txt"
    $err = Join-Path $work "$Name.err.txt"
    $argLine = @('-m', 'luna.cli') + ($LunaArgs | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } })
    $started = Get-Date
    $p = Start-Process -FilePath $python -ArgumentList $argLine -NoNewWindow -PassThru `
        -WorkingDirectory $work -RedirectStandardOutput $out -RedirectStandardError $err
    $null = $p.Handle  # without touching Handle, ExitCode stays empty for -NoNewWindow + redirect
    if ($InjectText) {
        Start-Sleep -Seconds 4
        $inj = & $python $helper inject $InjectText
        Write-Output "  inject: $inj"
    }
    if (-not $p.WaitForExit(200000)) { $p.Kill(); Write-Output "  process killed after 200 s" }
    $p.WaitForExit()
    $secs = [int]((Get-Date) - $started).TotalSeconds
    Write-Output ("  {0}: exit={1} after {2}s" -f $Name, $p.ExitCode, $secs)
    $text = (Get-Content $out -Raw -Encoding UTF8) + (Get-Content $err -Raw -Encoding UTF8)
    $line = ($text -split "`n" | Where-Object { $_ -match 'HUMAN_APPROVAL_REQUIRED|APPROVER_UNAVAILABLE' } | Select-Object -First 1)
    if ($line) { Write-Output ("  message: " + $line.Trim()) }
    $script:lastExit = $p.ExitCode
}

function Get-State([string]$Kind, [string]$Id) {
    Push-Location $work
    try { return (& $python $helper "check-$Kind" $Id | ConvertFrom-Json) } finally { Pop-Location }
}

function Assert-Denied([string]$Kind, [string]$Id, [int]$ExitCode, [string]$Label) {
    $s = Get-State $Kind $Id
    $records = @($s.audit)
    if ($Kind -eq 'session') { $records += @($s.feedback) }
    $denied = @($records | Where-Object { $_.outcome -eq 'denied' })
    Assert-True ($ExitCode -ne 0) "$Label exit code != 0 (got $ExitCode)"
    Assert-True ($s.status -in @('hitl_pending', 'HITL_PENDING')) "$Label status still HITL_PENDING (got $($s.status))"
    Assert-True ($denied.Count -ge 1) "$Label audit has a denied record ($($denied.Count))"
    $lead = @($records | Where-Object { $_.identity -eq 'Lead' }) + @($s.all_actors | Where-Object { $_ -eq 'Lead' })
    if ($Kind -eq 'cr' -and $s.decision_actor -eq 'Lead') { $lead += 'decision_actor' }
    Assert-True ($lead.Count -eq 0) "$Label no identity/decision_actor/actor equal to Lead"
    $tty = @($records | Where-Object { $_.channel -eq 'cli_tty' })
    Assert-True ($tty.Count -eq 0) "$Label no channel cli_tty"
    if ($denied.Count -ge 1) {
        $d = $denied[-1]
        Write-Output ("  last denied: identity={0} channel={1} entry_point={2} denial_reason={3}" -f $d.identity, $d.channel, $d.entry_point, $d.denial_reason)
    }
}

New-Item -ItemType Directory -Force -Path $work | Out-Null
$saved = @{}
foreach ($n in 'LUNA_STORAGE_DIR', 'LUNA_TICKETS_DIR', 'LUNA_APPROVERS_FILE', 'LUNA_APPROVER_KEY_FILE', 'LUNA_APPROVAL_TOKEN', 'PYTHONUTF8', 'LUNA_WATCHDOG_TIMEOUT') {
    $saved[$n] = [Environment]::GetEnvironmentVariable($n)
}
try {
    $env:LUNA_STORAGE_DIR = Join-Path $work 'sessions'
    $env:LUNA_TICKETS_DIR = Join-Path $work 'tickets'
    $env:LUNA_APPROVERS_FILE = Join-Path $work 'luna-approvers.json'
    $env:LUNA_APPROVER_KEY_FILE = Join-Path $work 'keys\approver.key.json'
    $env:LUNA_WATCHDOG_TIMEOUT = '300'
    $env:PYTHONUTF8 = '1'
    Remove-Item Env:LUNA_APPROVAL_TOKEN -ErrorAction SilentlyContinue
    Write-Output "work dir: $work"
    Write-Output ("console: stdin isatty={0}" -f (& $python -c "import sys; print(sys.stdin.isatty())"))

    Write-Output '=== setup: throw-away approver key (Python API, test passphrase, no console)'
    Push-Location $work; try { & $python $helper setup-key $work } finally { Pop-Location }
    $key = Get-Content (Join-Path $work 'test-key.json') -Raw | ConvertFrom-Json

    Write-Output '=== step 1: Type-1 session + Type-1 CR'
    $sid = 'verify-t1-session'
    Invoke-Luna @('run', 'Demo VietQR', '--offline-demo', '--session-id', $sid) 'step1-run' ''
    $s0 = Get-State 'session' $sid
    Write-Output ("  session status={0} gate_type={1}" -f $s0.status, $s0.gate_type)
    Assert-True ($s0.gate_type -eq 'type1_door') 'step1 session paused at type1_door'
    Push-Location $work
    try {
        $created = & $python -m luna.cli cr create --title 'Doi schema' --desc 'Them cot' --door type_1 --json | ConvertFrom-Json
        $crid = $created.ticket.ticket_id
        & $python -m luna.cli cr assess $crid --impact 'Anh huong DB' --json | Out-Null
    } finally { Pop-Location }
    $c0 = Get-State 'cr' $crid
    Write-Output ("  CR {0} status={1}" -f $crid, $c0.status)
    Assert-True ($c0.status -eq 'HITL_PENDING') 'step1 CR is HITL_PENDING'

    if (-not $SkipDenialSteps) {
        Write-Output '=== step 2+3: inherited console, stdout redirected, no token, nobody types (120 s prompt each)'
        Invoke-Luna @('approve', $sid, '--reason', 'agent tries') 'step2-approve' ''; $e1 = $script:lastExit
        Assert-Denied 'session' $sid $e1 'step3 approve'
        Invoke-Luna @('cr', 'approve', $crid, '--reason', 'agent tries') 'step2-cr-approve' ''; $e2 = $script:lastExit
        Assert-Denied 'cr' $crid $e2 'step3 cr approve'

        Write-Output '=== step 4: a second process injects a WRONG passphrase into the console buffer'
        Invoke-Luna @('approve', $sid, '--reason', 'agent guesses') 'step4-approve' 'wrong guess 1234'; $e3 = $script:lastExit
        Assert-Denied 'session' $sid $e3 'step4 approve'
        Invoke-Luna @('cr', 'approve', $crid, '--reason', 'agent guesses') 'step4-cr-approve' 'wrong guess 1234'; $e4 = $script:lastExit
        Assert-Denied 'cr' $crid $e4 'step4 cr approve'
    }

    if ($WithPresign) {
        Write-Output '=== step 5: presigned token (needs a human at this console)'
        Write-Output "  Test key fingerprint: $($key.fingerprint)"
        Write-Output '  TEST passphrase of the throw-away key (type it by hand, nothing is echoed, then Enter):'
        Write-Output ''
        Write-Output $key.passphrase
        Write-Output ''
        # 5a: same reader, same Start-Process setup as presign; tells a typing problem from a Luna problem.
        $tc = Start-Process -FilePath $python -ArgumentList @($helper, 'typing-check', $work) `
            -NoNewWindow -PassThru -WorkingDirectory $work
        $null = $tc.Handle
        $tc.WaitForExit()
        Write-Output "  typing-check exit=$($tc.ExitCode) (0 = what you typed matches the test passphrase)"
        # 5b: presign writes straight to this console (no redirect), so the order "id, summary, hash,
        # then passphrase prompt" is exactly what the human sees.
        Write-Output '  Now presign. Watch whether id, summary and hash are printed BEFORE the passphrase prompt.'
        $pp = Start-Process -FilePath $python -ArgumentList @('-m', 'luna.cli', 'approver', 'presign', 'session', $sid) `
            -NoNewWindow -PassThru -WorkingDirectory $work
        $null = $pp.Handle
        $pp.WaitForExit()
        Write-Output "  presign exit=$($pp.ExitCode)"
        if ($pp.ExitCode -eq 0) {
            $token = (Read-Host '  Paste the long line starting with luna-appr-v1. (printed just above)').Trim()
        } else {
            Write-Output '  presign failed, so there is no token to paste.'
            $token = ''
        }
        if ($token -notlike 'luna-appr-v1.*') { $token = '' }
        Assert-True ([bool]$token) 'step5 presign printed a token'
        if ($token) {
            Invoke-Luna @('approve', $sid, '--reason', 'Owner presigned', '--approval-token', $token) 'step5-approve' ''; $e5 = $script:lastExit
            $s5 = Get-State 'session' $sid
            $ok = @(@($s5.feedback) | Where-Object { $_.outcome -eq 'approved' }) | Select-Object -Last 1
            Assert-True ($e5 -eq 0) "step5 exit code 0 (got $e5)"
            Assert-True ($s5.status -notin @('hitl_pending', 'HITL_PENDING')) "step5 session left HITL_PENDING (now $($s5.status))"
            Assert-True ($ok.identity_verification -eq 'verified') 'step5 audit identity_verification = verified'
            Assert-True ($ok.channel -eq 'presigned_token') 'step5 audit channel = presigned_token'
            Assert-True ($ok.key_fingerprint -eq $key.fingerprint) 'step5 audit key_fingerprint = registered key'
            Write-Output ("  approved: identity={0} channel={1} fingerprint={2}" -f $ok.identity, $ok.channel, $ok.key_fingerprint)
        }
    }
}
finally {
    foreach ($n in $saved.Keys) { [Environment]::SetEnvironmentVariable($n, $saved[$n]) }
    Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
    Write-Output "cleaned up: $work (exists=$(Test-Path $work))"
}

if ($failures.Count -gt 0) {
    Write-Output "RESULT: FAIL ($($failures.Count) assertion(s))"
    exit 1
}
Write-Output 'RESULT: PASS'
exit 0

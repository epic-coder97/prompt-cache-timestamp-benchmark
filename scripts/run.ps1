<#
.SYNOPSIS
    Run the experiment with the active OpenCode credential.

.DESCRIPTION
    Reads the stored OpenCode credential with `opencode auth export` and puts it
    in OPENCODE_API_KEY for the child process only. The key is never printed and
    never written to disk. Pass the same arguments you would pass to
    src/run_experiment.py, for example:

        .\scripts\run.ps1 pilot
        .\scripts\run.ps1 all --run-id pce-20261207T1000Z

    If OPENCODE_API_KEY is already set it is left alone.
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]] $Rest
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "No virtual environment at $python. See README.md for the setup commands."
}

if (-not $env:OPENCODE_API_KEY) {
    $cli = $env:OPENCODE_CLI
    if (-not $cli -or -not (Test-Path $cli)) {
        $candidate = Get-ChildItem "$env:APPDATA\ai.opencode.desktop\cli\*\opencode-cli.exe" -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending | Select-Object -First 1
        if ($candidate) { $cli = $candidate.FullName }
    }
    if (-not $cli -or -not (Test-Path $cli)) {
        throw "No OPENCODE_API_KEY and no opencode CLI found. Set OPENCODE_CLI or the key."
    }
    $raw = (& $cli auth export 2>$null) -join "`n"
    $entries = $raw | ConvertFrom-Json
    $entry = $entries | Where-Object { $_.integrationID -eq 'opencode' -and $_.active -eq $true } |
        Select-Object -First 1
    if (-not $entry) { throw "opencode auth export has no active OpenCode credential." }
    $env:OPENCODE_API_KEY = $entry.value.access
}

Push-Location $root
try {
    # Start-Process is used instead of the call operator so that the runner's
    # progress messages on stderr are not promoted to PowerShell error records.
    $script = Join-Path $root 'src\run_experiment.py'
    $arguments = @($script) + @($Rest)
    $process = Start-Process -FilePath $python -ArgumentList $arguments `
        -NoNewWindow -Wait -PassThru
    $code = $process.ExitCode
}
finally {
    Pop-Location
}
exit $code

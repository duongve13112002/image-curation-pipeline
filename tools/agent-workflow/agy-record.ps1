# Decision 91: record one finished agy job in the ledger (agy_purge.py record). Dot-sourced by gemini-review.ps1 and
# gemini-launch.ps1 (Windows PowerShell 5.1). Bookkeeping must never change what the caller sees: the caller's
# $LASTEXITCODE is restored, nothing is thrown, and a failure is one visible warning line (never discarded).
function Record-AgyJob {
    param(
        [Parameter(Mandatory = $true)][string]$Python,
        [Parameter(Mandatory = $true)][string]$JobId,
        [Parameter(Mandatory = $true)][string]$Workspace,
        [Parameter(Mandatory = $true)][string]$Started
    )
    $savedExit = $global:LASTEXITCODE
    $savedPref = $ErrorActionPreference
    $problem = $null
    try {
        # Continue: under 'Stop' the recorder's own stderr would raise; both outcomes are caught below anyway.
        $ErrorActionPreference = 'Continue'
        $script = Join-Path $PSScriptRoot 'agy_purge.py'
        $text = & $Python -B -I $script record --job-id $JobId --workspace $Workspace --started $Started 2>&1 | Out-String
        if ($LASTEXITCODE -ne 0) { $problem = "recorder exit $LASTEXITCODE`: $($text.Trim())" }
    } catch {
        $problem = $_.Exception.Message
    } finally {
        $ErrorActionPreference = $savedPref
        $global:LASTEXITCODE = $savedExit
    }
    if ($problem) { Write-Warning "agy ledger: job $JobId was not recorded ($problem)" }
}

param([Parameter(ValueFromRemainingArguments = $true)][string[]]$AppArgs)
$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
Set-Location -LiteralPath $ProjectRoot
$PythonExe = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw 'Create .venv and install requirements first. See README.md.'
}
if (-not $AppArgs) { $AppArgs = @('doctor') }
if ($AppArgs[0] -eq 'editor') {
    $EditorOwner = [Guid]::NewGuid().ToString('N')
    $EditorArgs = @($AppArgs | Select-Object -Skip 1)
    $EditorExitCode = 0
    try {
        & $PythonExe -m auto_clip.launcher start --owner-token $EditorOwner @EditorArgs
        $EditorExitCode = $LASTEXITCODE
    } finally {
        # PowerShell can cancel a native invocation before Python finishes its
        # signal handler. A hidden helper stops only this invocation's server.
        $EditorCleanup = New-Object System.Diagnostics.ProcessStartInfo
        $EditorCleanup.FileName = $PythonExe
        $EditorCleanup.Arguments = "-m auto_clip.launcher stop --owner-token $EditorOwner --quiet"
        $EditorCleanup.WorkingDirectory = $ProjectRoot
        $EditorCleanup.UseShellExecute = $false
        $EditorCleanup.CreateNoWindow = $true
        $EditorCleanupProcess = [System.Diagnostics.Process]::Start($EditorCleanup)
        $null = $EditorCleanupProcess.WaitForExit(12000)
        $EditorCleanupProcess.Dispose()
    }
    exit $EditorExitCode
}
if ($AppArgs[0] -eq 'stop') {
    & $PythonExe -m auto_clip.launcher stop
    exit $LASTEXITCODE
}
& $PythonExe -m auto_clip @AppArgs
exit $LASTEXITCODE

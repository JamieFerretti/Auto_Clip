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
    & $PythonExe -m streamlit run (Join-Path $ProjectRoot 'app.py') --server.address 127.0.0.1
    exit $LASTEXITCODE
}
& $PythonExe -m auto_clip @AppArgs
exit $LASTEXITCODE

param(
    [string]$Persona,
    [switch]$Reset
)

$pythonCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"),
    (Join-Path $PSScriptRoot ".venv\Scripts\python.exe")
)

$python = $pythonCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $python) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) {
        $python = $cmd.Source
    }
}

if (-not $python) {
    throw "Python was not found. Install Python 3.12+ or update ingest.ps1 with your interpreter path."
}

$args = @("ingest.py")
if ($Persona) {
    $args += @("--persona", $Persona)
}
if ($Reset) {
    $args += "--reset"
}

& $python @args

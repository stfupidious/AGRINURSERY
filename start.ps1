$ErrorActionPreference = 'Stop'

$ProjectRoot = $PSScriptRoot
$BackendDir = Join-Path $ProjectRoot 'backend'
$FrontendDir = Join-Path $ProjectRoot 'frontend'
$VenvPython = Join-Path $BackendDir '.venv\Scripts\python.exe'
$Requirements = Join-Path $BackendDir 'requirements.txt'

if (-not (Test-Path -LiteralPath $VenvPython)) {
    $PyLauncher = Get-Command 'py.exe' -ErrorAction SilentlyContinue
    if ($PyLauncher) {
        & $PyLauncher.Source -3 -m venv (Join-Path $BackendDir '.venv')
    } else {
        $PythonExe = Get-Command 'python.exe' -ErrorAction SilentlyContinue
        if (-not $PythonExe) {
            $PythonCandidates = @('Python314', 'Python313', 'Python312') | ForEach-Object {
                Join-Path $env:LOCALAPPDATA "Programs\Python\$_\python.exe"
            }
            $PythonExePath = $PythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
            if (-not $PythonExePath) {
                throw 'Python 3.12 or newer is required. Install Python, then run this command again.'
            }
            & $PythonExePath -m venv (Join-Path $BackendDir '.venv')
        } else {
            & $PythonExe.Source -m venv (Join-Path $BackendDir '.venv')
        }
    }
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the backend Python environment.' }
}

& $VenvPython -c 'import sys; assert sys.version_info >= (3, 12)' 2>$null
if ($LASTEXITCODE -ne 0) { throw 'The backend needs Python 3.12 or newer. Recreate backend/.venv with Python 3.12 or newer.' }

if (-not (Test-Path -LiteralPath (Join-Path $BackendDir '.env'))) {
    Copy-Item -LiteralPath (Join-Path $BackendDir '.env.example') -Destination (Join-Path $BackendDir '.env')
}

& $VenvPython -c "import fastapi, uvicorn, pydantic, pandas, sklearn, joblib, dotenv, numpy, scipy; assert (sklearn.__version__, numpy.__version__, scipy.__version__, pandas.__version__, joblib.__version__) == ('1.9.1', '2.5.5', '1.18.1', '3.1.1', '1.6.0')" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing backend packages (first run only)...' -ForegroundColor Cyan
    & $VenvPython -m pip install -r $Requirements
    if ($LASTEXITCODE -ne 0) { throw 'Backend package installation failed.' }
}

if (-not (Test-Path -LiteralPath (Join-Path $FrontendDir 'node_modules\vite'))) {
    if (-not (Get-Command 'npm.cmd' -ErrorAction SilentlyContinue)) {
        throw 'Node.js 18 or newer with npm is required. Install Node.js, then run this command again.'
    }
    Write-Host 'Installing frontend packages (first run only)...' -ForegroundColor Cyan
    Push-Location $FrontendDir
    try {
        & npm.cmd install
        if ($LASTEXITCODE -ne 0) { throw 'Frontend package installation failed.' }
    } finally {
        Pop-Location
    }
}

$BackendCommand = "& '$VenvPython' run.py"
Start-Process -FilePath 'powershell.exe' -WorkingDirectory $BackendDir -ArgumentList @('-NoExit', '-Command', $BackendCommand) -WindowStyle Normal
Start-Process -FilePath 'powershell.exe' -WorkingDirectory $FrontendDir -ArgumentList @('-NoExit', '-Command', 'npm.cmd run dev') -WindowStyle Normal

Write-Host ''
Write-Host 'AgriNursery AI is starting in two windows.' -ForegroundColor Green
Write-Host 'Open the frontend URL printed by Vite. Press Ctrl+C in either window to stop that service.'

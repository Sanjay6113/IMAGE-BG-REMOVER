param([switch]$SkipInstaller)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $repo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = 'python' }
Push-Location $repo
try {
    & $python tools/download_model.py
    if ($LASTEXITCODE -ne 0) { throw 'Model download or checksum verification failed.' }

    & $python -m PyInstaller --noconfirm --clean --onedir --windowed `
        --name 'BG Remover' `
        --add-data 'models\u2net_human_seg.onnx;models' `
        --collect-binaries onnxruntime `
        run.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }

    if (-not $SkipInstaller) {
        $candidates = @(
            (Get-Command ISCC.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
            (Join-Path $repo 'tools\InnoSetup\ISCC.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
            (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 7\ISCC.exe'),
            (Join-Path $env:ProgramFiles 'Inno Setup 7\ISCC.exe')
        ) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }
        $iscc = $candidates | Select-Object -First 1
        if (-not $iscc) { throw 'Inno Setup compiler (ISCC.exe) is required for the installer.' }
        & $iscc installer.iss
        if ($LASTEXITCODE -ne 0) { throw 'Installer build failed.' }
    }
}
finally { Pop-Location }

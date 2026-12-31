# Uso: .\instalar.ps1            instala as dependências; a skill funciona dentro deste projeto
#      .\instalar.ps1 -Global    também deixa a skill disponível em qualquer pasta
param([switch]$Global)
$ErrorActionPreference = 'Stop'

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    winget install --id Gyan.FFmpeg --exact --accept-source-agreements --accept-package-agreements
}

$py = "$PSScriptRoot\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    # 3.13: o motor exige PyAV < 19, que pode não ter pacote pronto para Python mais novo
    py -3.13 -m venv "$PSScriptRoot\.venv"
    if ($LASTEXITCODE) { throw 'Instale o Python 3.13: winget install --id Python.Python.3.13 --exact' }
}
& $py -m pip install --upgrade -r "$PSScriptRoot\requirements.txt"
if ($LASTEXITCODE) { throw 'Falha ao instalar as dependências Python.' }
# As duas versões gravam na mesma pasta: tirar a comum antes de pôr a que usa a placa de vídeo (DirectML).
& $py -m pip uninstall -q -y onnxruntime onnxruntime-directml
& $py -m pip install -q --no-deps onnxruntime-directml==1.24.4
if ($LASTEXITCODE) { throw 'Falha ao instalar a leitura de tela.' }

if ($Global) {
    $destino = "$HOME\.claude\skills\ledor-reels"
    if (Test-Path $destino) { Write-Host "Já existe: $destino" }
    else {
        New-Item -ItemType Directory -Force (Split-Path $destino) | Out-Null
        New-Item -ItemType Junction -Path $destino -Target "$PSScriptRoot\.claude\skills\ledor-reels" | Out-Null
        Write-Host "Skill disponível em qualquer pasta: $destino"
    }
}
Write-Host 'Pronto. Interface: abra o arquivo "Abrir Garimposts.cmd". No Claude Code: /ledor-reels <url>'

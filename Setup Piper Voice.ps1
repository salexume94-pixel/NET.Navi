$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install piper-tts
if ($LASTEXITCODE -ne 0) { throw 'Piper installation failed.' }
New-Item -ItemType Directory -Force 'models/piper' | Out-Null
python -m piper.download_voices en_US-amy-medium --download-dir models/piper
if ($LASTEXITCODE -ne 0) { throw 'Voice download failed.' }
Write-Host 'Piper voice installed. Run python nora_local.py --test-mic.'

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
python -m pip install faster-whisper sounddevice numpy
if ($LASTEXITCODE -ne 0) { throw 'Speech dependency installation failed.' }
python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-base.en', local_dir='models/whisper-base.en')"
if ($LASTEXITCODE -ne 0) { throw 'Whisper model download failed.' }
Write-Host 'Whisper setup complete. Run python nora_local.py --test-mic.'

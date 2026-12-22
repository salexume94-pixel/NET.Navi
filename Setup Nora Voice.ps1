$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$recognizers = @([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers())
if (-not ($recognizers | Where-Object { $_.Culture.Name -eq 'en-US' })) {
    throw 'No en-US desktop speech recognizer. Install English (United States) speech in Windows Settings > Time & language > Language & region.'
}
$source = Join-Path $PSScriptRoot 'LocalVoice.cs'
$target = Join-Path $PSScriptRoot 'LocalVoice.exe'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $compiler)) { $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe' }
if (-not (Test-Path $compiler)) { throw 'Windows .NET Framework C# compiler not found.' }
$speechAssembly = [System.Speech.Recognition.SpeechRecognitionEngine].Assembly.Location
& $compiler /nologo /target:exe "/reference:$speechAssembly" "/out:$target" $source
if ($LASTEXITCODE -ne 0) { throw 'Voice helper compilation failed.' }
& $target Check
if ($LASTEXITCODE -ne 0) { throw 'Voice helper check failed.' }
Write-Host 'Voice helper ready. Run python nora_local.py --test-mic to verify your microphone.'

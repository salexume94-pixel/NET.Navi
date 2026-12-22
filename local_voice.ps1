param([ValidateSet("Check","Listen","Speak")][string]$Mode="Check")
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
[Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Speech
if ($Mode -eq "Check") {
  $r = @([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | ForEach-Object {$_.Culture.Name})
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  try { [pscustomobject]@{recognizers=$r;voices=@($s.GetInstalledVoices() | ForEach-Object {$_.VoiceInfo.Name})} | ConvertTo-Json -Compress }
  finally { $s.Dispose() }
} elseif ($Mode -eq "Listen") {
  $id = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | Where-Object {$_.Culture.Name -eq "en-US"} | Select-Object -First 1
  if (-not $id) { throw "No installed en-US desktop speech recognizer." }
  $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($id.Id)
  try {
    $engine.SetInputToDefaultAudioDevice()
    $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $engine.InitialSilenceTimeout = [TimeSpan]::FromSeconds(5)
    $engine.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(1000)
    $result = $engine.Recognize([TimeSpan]::FromSeconds(10))
    if ($result) { $result.Text }
  } finally { $engine.Dispose() }
} else {
  $msg = [Console]::In.ReadToEnd()
  if($msg.Trim()) {
    $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try { $s.Speak($msg) } finally { $s.Dispose() }
  }
}


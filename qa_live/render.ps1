param([switch]$Validation)
$ErrorActionPreference = 'Stop'
$file=if($Validation){'validation.json'}else{'paired.json'}
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice.SelectVoice('Microsoft Irina Desktop')
$target=Join-Path $PWD 'paired-audio'
New-Item -ItemType Directory -Force $target | Out-Null
$i=0
try {
  foreach ($item in (Get-Content -Raw -Encoding UTF8 "$PSScriptRoot/$file" | ConvertFrom-Json)) {
    $voice.SetOutputToWaveFile("$target/$i.wav")
    $voice.Speak($item[0])
    $voice.SetOutputToNull()
    $i++
  }
} finally {$voice.Dispose()}
Write-Output $i

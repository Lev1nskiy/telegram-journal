param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONUTF8='1'
$env:PYTHONIOENCODING='utf-8'
$env:PYTHONNOUSERSITE='1'
Remove-Item Env:\PYTHONPATH -ErrorAction SilentlyContinue
foreach($name in 'BOT_TOKEN','GROQ_API_KEY','VOICE_ENABLED','JOURNAL_ICON_CATALOG'){
  Remove-Item -LiteralPath "Env:\$name" -ErrorAction SilentlyContinue
}
foreach($entry in (Get-Content -LiteralPath '.\SHA256SUMS' -Encoding UTF8)){
  $expect,$path=$entry -split '  ',2
  if ($path -notmatch '^[A-Za-z0-9._-]+$' -or (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $expect){throw 'Package integrity error'}
}
if (!(Test-Path -LiteralPath '.\.venv\Scripts\python.exe')){
  py -3.12 -m venv .venv
  if($LASTEXITCODE){throw 'Python 3.12 required'}
}
$python = (Resolve-Path '.\.venv\Scripts\python.exe').Path
& $python -m pip install --no-input --only-binary=:all: --disable-pip-version-check -r qa.lock
if($LASTEXITCODE){throw 'Dependency check failed'}
& $python -B -m unittest -q test_iphone *> test-iphone.log
if($LASTEXITCODE){throw 'Self-test failed. See test-iphone.log'}
Write-Host 'Local preflight complete. No live result yet.'
if(!$CheckOnly){
  & $python -B iphone.py
  if($LASTEXITCODE){throw 'Probe stopped'}
}

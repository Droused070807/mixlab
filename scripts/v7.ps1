<#
Runs V7 on Windows against the existing MixLab containers.

  .\scripts\v7.ps1 doctor                 check both containers, change nothing
  .\scripts\v7.ps1 analyze                Beat This! + Demucs for new recordings
  .\scripts\v7.ps1 benchmark RUN [-Pairs 30]
  .\scripts\v7.ps1 listen RUN SESSION [-Trials 12] [-Split development]
  .\scripts\v7.ps1 results SESSION
  .\scripts\v7.ps1 learn SESSION [SESSION ...]

GPU steps run inside mixlab-ai. CPU steps run in short-lived containers that
borrow the worker's volumes. Running containers are never stopped or replaced.
#>
param(
  [Parameter(Mandatory, Position=0)][ValidateSet('doctor','analyze','benchmark','listen','results','learn')][string]$Command,
  [Parameter(ValueFromRemainingArguments)][string[]]$Names = @(),
  [int]$Pairs = 30, [int]$Trials = 12, [int]$Port = 8880,
  [ValidateSet('development','validation','cross')][string]$Split = 'development',
  [ValidateSet('v3','v6','v7')][string[]]$Arms = @('v3','v6'),
  [string]$Worker = 'mixlab-worker-1', [string]$Ai = 'mixlab-ai', [string]$AiPython = 'python'
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$paths = @('-e','MIXLAB_AUDIO_INPUT=/media/music','-e','MIXLAB_AUDIO_ANALYSIS=/state/analysis','-e','MIXLAB_V7_STATE=/state/v7')
function Check { if ($LASTEXITCODE -ne 0) { throw "Step failed with exit code $LASTEXITCODE" } }
function Name([string]$value, [string]$what) { if ($value -notmatch '^[A-Za-z0-9._-]+$') { throw "Give a simple $what name" } }

$Run, $Session = $Names[0], $Names[1]
$image = docker inspect $Worker --format '{{.Config.Image}}'; Check
function Cpu {
  docker run --rm -u 0 --volumes-from $Worker -v "${repo}:/code:ro" -w /code @paths --entrypoint /opt/audio/bin/python $image -m @args; Check
}
function Gpu {
  # Copy current code instead of assuming how mixlab-ai was mounted or built.
  docker exec -u 0 $Ai mkdir -p /opt/mixlab-v7; Check
  docker cp "$repo\audio_engine" "${Ai}:/opt/mixlab-v7/"; Check
  docker cp "$repo\scripts" "${Ai}:/opt/mixlab-v7/"; Check
  docker exec -u 0 -w /opt/mixlab-v7 @paths $Ai $AiPython -m @args; Check
}

switch ($Command) {
  'doctor'    { Write-Host "CPU ($Worker image)"; Cpu audio_engine.v7_evidence doctor
                Write-Host "GPU ($Ai)"; Gpu audio_engine.v7_evidence doctor }
  'analyze'   { Gpu audio_engine.v7_evidence run }
  'benchmark' { Name $Run 'run'
                docker run --rm -u 0 --volumes-from $Worker --entrypoint test $image -f "/state/v7/runs/$Run/plan.json"
                if ($LASTEXITCODE -ne 0) { Cpu scripts.v7_benchmark plan $Run --pairs $Pairs }
                Cpu scripts.v7_benchmark render $Run
                Gpu scripts.v7_benchmark measure $Run
                Cpu scripts.v7_benchmark report $Run }
  'listen'    { Name $Run 'run'; Name $Session 'session'
                docker run --rm -u 0 --volumes-from $Worker --entrypoint test $image -d "/state/v7/sessions/$Session"
                if ($LASTEXITCODE -ne 0) { Cpu scripts.v7_benchmark session $Run $Session --arms @Arms --trials $Trials --split $Split }
                Write-Host "Open http://127.0.0.1:$Port  (Ctrl+C stops the page; votes are kept)"
                docker run --rm -it -u 0 -p "127.0.0.1:${Port}:${Port}" --volumes-from $Worker -v "${repo}:/code:ro" -w /code `
                  --entrypoint /opt/audio/bin/python $image -m scripts.blind_listen "/state/v7/sessions/$Session" --port $Port --bind 0.0.0.0 }
  'results'   { Name $Run 'session'; Cpu scripts.v7_benchmark results $Run }
  'learn'     { if (-not $Names) { throw 'Give at least one session name' }
                $all = @($Names | ForEach-Object { Name $_ 'session'; "/state/v7/sessions/$_" })
                Cpu scripts.v7_preference @all }
}

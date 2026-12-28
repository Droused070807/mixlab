<#
Runs V7 on Windows against the existing MixLab containers.

  .\scripts\v7.ps1 doctor                 check both containers, change nothing
  .\scripts\v7.ps1 analyze                Beat This! + Demucs for new recordings
  .\scripts\v7.ps1 benchmark RUN [-Pairs 30]
  .\scripts\v7.ps1 listen RUN SESSION [-Trials 12] [-Split development]
  .\scripts\v7.ps1 results SESSION
  .\scripts\v7.ps1 report RUN             measured comparisons; read after listening
  .\scripts\v7.ps1 learn SESSION [SESSION ...]

Every step runs in a short-lived container that borrows the worker's volumes, so
all stages see the same /state. GPU steps use mixlab-ai-v7, an image made once
from mixlab-ai (installed models included) plus SciPy. Making it pauses mixlab-ai
briefly and changes nothing in it. Use -Rebuild after changing mixlab-ai.
#>
param(
  [Parameter(Mandatory, Position=0)][ValidateSet('doctor','analyze','benchmark','listen','results','report','learn')][string]$Command,
  [Parameter(ValueFromRemainingArguments)][string[]]$Names = @(),
  [int]$Pairs = 30, [int]$Trials = 12, [int]$Port = 8880,
  [ValidateSet('development','validation','cross')][string]$Split = 'development',
  [ValidateSet('v3','v6','v7')][string[]]$Arms = @('v3','v6'),
  [string]$Worker = 'mixlab-worker-1', [string]$Ai = 'mixlab-ai', [switch]$Rebuild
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
function Exists([string]$path) {
  # Lists the path without failing, so Docker does not print an error hint.
  $found = docker run --rm -u 0 --volumes-from $Worker --entrypoint sh $image -c "ls $path 2>/dev/null || true"; Check
  return [bool]$found
}
function Gpu {
  if ($Rebuild -or -not (docker images -q 'mixlab-ai-v7:latest')) {
    Write-Host "Preparing the mixlab-ai-v7 image from $Ai (first run only)"
    docker commit $Ai mixlab-ai-v7:base; Check
    docker build -t mixlab-ai-v7:latest --build-arg BASE=mixlab-ai-v7:base -f "$repo/docker/v7-ai.Dockerfile" "$repo/docker"; Check
    $script:Rebuild = $false
  }
  # The AI container's own volumes may hold model caches; the worker's come last so its /state wins.
  docker run --rm --gpus all -u 0 --volumes-from $Ai --volumes-from $Worker -v "${repo}:/code:ro" -w /code @paths --entrypoint python mixlab-ai-v7:latest -m @args; Check
}

switch ($Command) {
  'doctor'    { Write-Host "CPU ($Worker image)"; Cpu audio_engine.v7_evidence doctor --need cpu
                Write-Host "GPU ($Ai)"; Gpu audio_engine.v7_evidence doctor --need gpu }
  'analyze'   { Gpu audio_engine.v7_evidence run }
  'benchmark' { Name $Run 'run'
                if (-not (Exists "/state/v7/runs/$Run/plan.json")) { Cpu scripts.v7_benchmark plan $Run --pairs $Pairs }
                Cpu scripts.v7_benchmark render $Run
                Gpu scripts.v7_benchmark measure $Run
                Cpu scripts.v7_benchmark report $Run }
  'listen'    { Name $Run 'run'; Name $Session 'session'
                if (-not (Exists "/state/v7/sessions/$Session/blind-trials.json")) { Cpu scripts.v7_benchmark session $Run $Session --arms @Arms --trials $Trials --split $Split }
                Write-Host "Open http://127.0.0.1:$Port  (Ctrl+C stops the page; votes are kept)"
                docker run --rm -it -u 0 -p "127.0.0.1:${Port}:${Port}" --volumes-from $Worker -v "${repo}:/code:ro" -w /code `
                  --entrypoint /opt/audio/bin/python $image -m scripts.blind_listen "/state/v7/sessions/$Session" --port $Port --bind 0.0.0.0 }
  'results'   { Name $Run 'session'; Cpu scripts.v7_benchmark results $Run }
  'report'    { Name $Run 'run'; Cpu scripts.v7_benchmark report $Run --show }
  'learn'     { if (-not $Names) { throw 'Give at least one session name' }
                $all = @($Names | ForEach-Object { Name $_ 'session'; "/state/v7/sessions/$_" })
                Cpu scripts.v7_preference @all }
}

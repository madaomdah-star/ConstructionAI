<#
.SYNOPSIS
    Decisive diagnostic for the Hermes -> Ollama -> qwen3.5:9b tool loop.

.DESCRIPTION
    Answers three questions in ~3 minutes, each with observable evidence:

      T1  Is the model actually installed and reachable?
      T2  Does qwen3.5:9b emit tool_calls when the request is STREAMED?
          (Hermes streams; the passing test in the state doc used stream:false.
           A stream-only failure explains "sometimes does not invoke a tool"
           while direct API tests pass.)
      T3  What is the real token throughput and load time at a sane context
          size? (Quantifies the 20-60s latency instead of guessing.)

    Read-only. Changes nothing in Hermes or Ollama config.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\hermes-decisive-diagnostic.ps1
#>

[CmdletBinding()]
param(
    [string] $OllamaHost = 'http://127.0.0.1:11434',
    [string] $Model      = 'qwen3.5:9b',
    [int]    $NumCtx     = 16384,
    [int]    $TimeoutSec = 180
)

$ErrorActionPreference = 'Stop'
$results = [System.Collections.Generic.List[object]]::new()

function Add-Result {
    param($Test, $Status, $Evidence)
    $results.Add([pscustomobject]@{ Test = $Test; Status = $Status; Evidence = $Evidence })
    $color = switch ($Status) { 'PASS' { 'Green' } 'FAIL' { 'Red' } default { 'Yellow' } }
    Write-Host ("[{0,-4}] {1} :: {2}" -f $Status, $Test, $Evidence) -ForegroundColor $color
}

# Tool schema shaped like a real Hermes tool, not a synthetic calculator.
$toolSchema = @(
    @{
        type     = 'function'
        function = @{
            name        = 'write_file'
            description = 'Write text content to a file on disk.'
            parameters  = @{
                type       = 'object'
                properties = @{
                    path    = @{ type = 'string'; description = 'File path' }
                    content = @{ type = 'string'; description = 'Exact file content' }
                }
                required   = @('path', 'content')
            }
        }
    }
)

$userPrompt = 'Create a file named hermes-tool-proof.txt containing exactly: HERMES_TOOL_CALL_OK. Use the write_file tool.'

# ---------------------------------------------------------------- T1: model
Write-Host "`n=== T1  Model availability ===" -ForegroundColor Cyan
try {
    $models = (Invoke-RestMethod -Uri "$OllamaHost/v1/models" -Method Get -TimeoutSec 15).data.id
    if ($models -contains $Model) {
        Add-Result 'T1 model-available' 'PASS' "$Model listed ($($models.Count) models total)"
    } else {
        Add-Result 'T1 model-available' 'FAIL' "'$Model' NOT in: $($models -join ', ')"
        Write-Host 'Aborting: fix the model name/tag first.' -ForegroundColor Red
        return
    }
} catch {
    Add-Result 'T1 model-available' 'FAIL' $_.Exception.Message
    return
}

# ----------------------------------------------- T2a: tool call, stream=false
Write-Host "`n=== T2a Tool call, stream = false (baseline regression) ===" -ForegroundColor Cyan
$bodyNoStream = @{
    model       = $Model
    messages    = @(@{ role = 'user'; content = $userPrompt })
    tools       = $toolSchema
    tool_choice = 'auto'
    stream      = $false
} | ConvertTo-Json -Depth 12 -Compress

try {
    $sw   = [Diagnostics.Stopwatch]::StartNew()
    $resp = Invoke-RestMethod -Uri "$OllamaHost/v1/chat/completions" -Method Post `
                -ContentType 'application/json' -Body $bodyNoStream -TimeoutSec $TimeoutSec
    $sw.Stop()
    $tc = $resp.choices[0].message.tool_calls
    if ($tc) {
        Add-Result 'T2a tool_calls (non-stream)' 'PASS' `
            ("$($tc[0].function.name) args=$($tc[0].function.arguments) in $([math]::Round($sw.Elapsed.TotalSeconds,1))s")
    } else {
        Add-Result 'T2a tool_calls (non-stream)' 'FAIL' `
            ("no tool_calls; content='" + ($resp.choices[0].message.content -replace '\s+',' ').Substring(0, [Math]::Min(120, $resp.choices[0].message.content.Length)) + "'")
    }
} catch {
    Add-Result 'T2a tool_calls (non-stream)' 'FAIL' $_.Exception.Message
}

# ------------------------------------------------ T2b: tool call, stream=true
Write-Host "`n=== T2b Tool call, stream = true (THE decisive test) ===" -ForegroundColor Cyan
$bodyStream = @{
    model       = $Model
    messages    = @(@{ role = 'user'; content = $userPrompt })
    tools       = $toolSchema
    tool_choice = 'auto'
    stream      = $true
} | ConvertTo-Json -Depth 12 -Compress

try {
    $sw  = [Diagnostics.Stopwatch]::StartNew()
    $raw = (Invoke-WebRequest -Uri "$OllamaHost/v1/chat/completions" -Method Post `
                -ContentType 'application/json' -Body $bodyStream -TimeoutSec $TimeoutSec `
                -UseBasicParsing).Content
    $sw.Stop()

    if ($raw -match '"tool_calls"') {
        Add-Result 'T2b tool_calls (stream)' 'PASS' `
            "tool_calls present in SSE deltas ($([math]::Round($sw.Elapsed.TotalSeconds,1))s)"
    } else {
        # Reconstruct the streamed text so we can see what came back instead.
        $text = ($raw -split "`n" |
                 Where-Object { $_ -like 'data: {*' } |
                 ForEach-Object {
                     try { ($_.Substring(6) | ConvertFrom-Json).choices[0].delta.content } catch { $null }
                 }) -join ''
        $snippet = ($text -replace '\s+', ' ')
        if ($snippet.Length -gt 160) { $snippet = $snippet.Substring(0, 160) }
        Add-Result 'T2b tool_calls (stream)' 'FAIL' "NO tool_calls in stream. Text returned: '$snippet'"
    }
} catch {
    Add-Result 'T2b tool_calls (stream)' 'FAIL' $_.Exception.Message
}

# ------------------------------------------------------ T3: latency / throughput
Write-Host "`n=== T3  Throughput at num_ctx = $NumCtx ===" -ForegroundColor Cyan
$bodyPerf = @{
    model      = $Model
    messages   = @(@{ role = 'user'; content = 'Reply with exactly: HERMES_PERF_OK' })
    stream     = $false
    keep_alive = '30m'
    options    = @{ num_ctx = $NumCtx; num_predict = 64; temperature = 0 }
} | ConvertTo-Json -Depth 8 -Compress

try {
    $p = Invoke-RestMethod -Uri "$OllamaHost/api/chat" -Method Post `
            -ContentType 'application/json' -Body $bodyPerf -TimeoutSec $TimeoutSec

    $loadS   = [math]::Round($p.load_duration / 1e9, 2)
    $totalS  = [math]::Round($p.total_duration / 1e9, 2)
    $evalS   = if ($p.eval_duration) { $p.eval_duration / 1e9 } else { 0 }
    $tps     = if ($evalS -gt 0) { [math]::Round($p.eval_count / $evalS, 1) } else { 0 }
    $status  = if ($tps -ge 15) { 'PASS' } elseif ($tps -ge 5) { 'WARN' } else { 'FAIL' }

    Add-Result 'T3 throughput' $status "$tps tok/s | load ${loadS}s | total ${totalS}s | ctx $NumCtx"
    if ($status -ne 'PASS') {
        Write-Host '  -> Below ~15 tok/s the agent tool loop will feel broken (each turn = several passes).' -ForegroundColor Yellow
        Write-Host '  -> Check GPU offload:  ollama ps      (look for 100% GPU vs CPU)' -ForegroundColor Yellow
    }
} catch {
    Add-Result 'T3 throughput' 'FAIL' $_.Exception.Message
}

# ------------------------------------------------------------------- verdict
Write-Host "`n================ SUMMARY ================" -ForegroundColor Cyan
$results | Format-Table -AutoSize

$t2a = ($results | Where-Object Test -like 'T2a*').Status
$t2b = ($results | Where-Object Test -like 'T2b*').Status

Write-Host "`nVERDICT" -ForegroundColor Cyan
if ($t2a -eq 'PASS' -and $t2b -eq 'FAIL') {
    Write-Host 'STREAMING is the fault line. The model emits tool_calls only when stream=false.' -ForegroundColor Red
    Write-Host 'Action: disable streaming in the Hermes provider, or upgrade Ollama, then retest in Hermes.' -ForegroundColor Red
} elseif ($t2a -eq 'PASS' -and $t2b -eq 'PASS') {
    Write-Host 'Model layer is fully healthy in both modes. The fault is in Hermes:' -ForegroundColor Yellow
    Write-Host '  1. active model mismatch (config default = ollama/dolphin3:8b) -> force qwen3.5:9b' -ForegroundColor Yellow
    Write-Host '  2. Hermes tool-schema adapter, or latency-driven interruption (see T3)' -ForegroundColor Yellow
} else {
    Write-Host 'Model layer regressed since the last state doc. Fix Ollama/model before touching Hermes.' -ForegroundColor Red
}

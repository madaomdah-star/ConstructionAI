<#
.SYNOPSIS
    Measures how much of the tool-call latency is hidden reasoning ("thinking").

.DESCRIPTION
    qwen3.5:9b reports the "thinking" capability. On this hardware the model runs
    at ~8.6 tok/s, so every reasoning token costs ~116 ms. If a tool call takes 25s,
    most of that is reasoning, not the ~40 tokens of JSON that actually matter.

    This script issues the SAME tool-call request twice via /api/chat:
        A) thinking ON  (default)
        B) thinking OFF (think = false)
    and reports generated tokens + wall time for each.

    Uses num_ctx 8192 to reduce KV-cache VRAM pressure. Read-only.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\hermes-thinking-benchmark.ps1
#>

[CmdletBinding()]
param(
    [string] $OllamaHost = 'http://127.0.0.1:11434',
    [string] $Model      = 'qwen3.5:9b',
    [int]    $NumCtx     = 8192,
    [int]    $TimeoutSec = 240
)

$ErrorActionPreference = 'Stop'

$tools = @(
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

$prompt = 'Create a file named hermes-tool-proof.txt containing exactly: HERMES_TOOL_CALL_OK. Use the write_file tool.'

function Invoke-ToolCallTest {
    param(
        [string]  $Label,
        [nullable[bool]] $Think
    )

    $body = @{
        model      = $Model
        messages   = @(@{ role = 'user'; content = $prompt })
        tools      = $tools
        stream     = $false
        keep_alive = '60m'
        options    = @{ num_ctx = $NumCtx; temperature = 0 }
    }
    if ($null -ne $Think) { $body.think = $Think }

    $json = $body | ConvertTo-Json -Depth 12 -Compress

    Write-Host "`n--- $Label ---" -ForegroundColor Cyan
    try {
        $sw = [Diagnostics.Stopwatch]::StartNew()
        $r  = Invoke-RestMethod -Uri "$OllamaHost/api/chat" -Method Post `
                  -ContentType 'application/json' -Body $json -TimeoutSec $TimeoutSec
        $sw.Stop()

        $tc       = $r.message.tool_calls
        $called   = if ($tc) { $tc[0].function.name } else { '(none)' }
        $evalS    = if ($r.eval_duration) { $r.eval_duration / 1e9 } else { 0 }
        $tps      = if ($evalS -gt 0) { [math]::Round($r.eval_count / $evalS, 1) } else { 0 }
        $thinkLen = if ($r.message.thinking) { $r.message.thinking.Length } else { 0 }

        [pscustomobject]@{
            Mode         = $Label
            ToolCalled   = $called
            WallSeconds  = [math]::Round($sw.Elapsed.TotalSeconds, 1)
            GenTokens    = $r.eval_count
            TokPerSec    = $tps
            ThinkingChars= $thinkLen
        }
    } catch {
        Write-Host "  FAILED: $($_.Exception.Message)" -ForegroundColor Red
        [pscustomobject]@{
            Mode = $Label; ToolCalled = 'ERROR'; WallSeconds = $null
            GenTokens = $null; TokPerSec = $null; ThinkingChars = $null
        }
    }
}

# Warm the model so load time does not pollute run A.
Write-Host 'Warming model (loading into memory)...' -ForegroundColor DarkGray
try {
    $warm = @{ model = $Model; messages = @(@{ role='user'; content='hi' })
               stream = $false; keep_alive = '60m'
               options = @{ num_ctx = $NumCtx; num_predict = 1 } } | ConvertTo-Json -Depth 6 -Compress
    Invoke-RestMethod -Uri "$OllamaHost/api/chat" -Method Post -ContentType 'application/json' `
        -Body $warm -TimeoutSec $TimeoutSec | Out-Null
} catch {
    Write-Host "  warm-up failed: $($_.Exception.Message)" -ForegroundColor Yellow
}

$out = @(
    Invoke-ToolCallTest -Label 'A. thinking ON (default)' -Think $null
    Invoke-ToolCallTest -Label 'B. thinking OFF'          -Think $false
)

Write-Host "`n================ RESULT ================" -ForegroundColor Cyan
$out | Format-Table -AutoSize

$a = $out[0]; $b = $out[1]
if ($a.WallSeconds -and $b.WallSeconds -and $b.ToolCalled -eq 'write_file') {
    $gain = [math]::Round($a.WallSeconds / [math]::Max($b.WallSeconds, 0.1), 1)
    Write-Host "`nSpeedup with thinking disabled: ${gain}x  ($($a.WallSeconds)s -> $($b.WallSeconds)s)" -ForegroundColor Green
    if ($b.WallSeconds -le 8) {
        Write-Host 'Under 8s per tool decision: the Hermes loop should stop timing out.' -ForegroundColor Green
        Write-Host 'ACTION: disable thinking / set reasoning minimal in Hermes, then rerun the write->read test.' -ForegroundColor Green
    } else {
        Write-Host 'Still slow even without reasoning: the CPU/GPU split is the binding constraint.' -ForegroundColor Yellow
        Write-Host 'ACTION: move to a smaller model (<4.5 GB) or run the loop on a cloud model.' -ForegroundColor Yellow
    }
} elseif ($b.ToolCalled -ne 'write_file') {
    Write-Host "`nWARNING: with thinking OFF the model did not emit the tool call." -ForegroundColor Red
    Write-Host 'This model may need reasoning to select tools. Keep thinking ON and solve latency by model size instead.' -ForegroundColor Red
}

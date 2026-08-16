#!/usr/bin/env pwsh
# Run the full ConstructionAI lifecycle locally.
# Usage: .\scripts\run_local.ps1 [pdf_path]
# Requires the uvicorn server already running on http://127.0.0.1:8000
$ErrorActionPreference = 'Stop'
$BASE = 'http://127.0.0.1:8000'
$pdf = if ($args.Count -ge 1) { $args[0] } else { 'data\sample.pdf' }

if (-not (Test-Path $pdf)) {
  Write-Host "PDF not found at $pdf" -ForegroundColor Red
  Write-Host 'Drop your structural PDF at data\sample.pdf, or pass its path.'
  exit 1
}

Write-Host "1) Health check..." -ForegroundColor Cyan
$hkg = (Invoke-WebRequest "$BASE/health" -UseBasicParsing).Content
Write-Host "   $hkg"

Write-Host "2) Uploading $pdf ..." -ForegroundColor Cyan
Add-Type -AssemblyName System.Net.Http
$handler = New-Object System.Net.Http.HttpClientHandler
$client = New-Object System.Net.Http.HttpClient($handler)
$content = New-Object System.Net.Http.MultipartFormDataContent
$fileStream = [System.IO.File]::OpenRead((Resolve-Path $pdf))
$fileContent = New-Object System.Net.Http.StreamContent($fileStream)
$fileContent.Headers.ContentType = New-Object System.Net.Http.Headers.MediaTypeHeaderValue('application/pdf')
$content.Add($fileContent, 'file', (Split-Path $pdf -Leaf))
$respMsg = $client.PostAsync("$BASE/api/upload", $content).Result
$upload = $respMsg.Content.ReadAsStringAsync().Result | ConvertFrom-Json
$fileStream.Close()
$jobId = $upload.job_id
Write-Host "   job_id = $jobId"

Write-Host "3) Triggering analysis..." -ForegroundColor Cyan
Invoke-WebRequest "$BASE/api/process/$jobId" -Method Post -Body '{}' -ContentType application/json -UseBasicParsing | Out-Null

Write-Host "4) Waiting for completion..." -ForegroundColor Cyan -NoNewline
for ($i = 0; $i -lt 1200; $i++) {
  Start-Sleep -Milliseconds 500
  $st = (Invoke-WebRequest "$BASE/api/status/$jobId" -UseBasicParsing).Content | ConvertFrom-Json
  if ($st.status -eq 'completed' -or $st.status -eq 'failed') { break }
  Write-Host '.' -NoNewline
}
Write-Host ''
Write-Host "   status=$($st.status) progress=$($st.progress) stage=$($st.stage)"

if ($st.status -ne 'completed') {
  Write-Host "Job failed: $($st.error)" -ForegroundColor Red
  exit 1
}

Write-Host "5) Results summary:" -ForegroundColor Cyan
$res = (Invoke-WebRequest "$BASE/api/results/$jobId" -UseBasicParsing).Content | ConvertFrom-Json
Write-Host "   members detected : $($res.members.Count)"
Write-Host "   reinforcement   : $($res.reinforcement.Count)"
$boqResp = (Invoke-WebRequest "$BASE/api/boq/$jobId" -UseBasicParsing).Content | ConvertFrom-Json
$boq = $boqResp.boq
$rows = if ($boq) { $boq.rows } else { @() }
$total = 0; foreach ($r in $rows) { $total += $r.amount }
Write-Host "   BOQ rows         : $($rows.Count)  total=$([math]::Round($total,2))"

Write-Host "6) Downloads triggered:" -ForegroundColor Cyan
$downloadUrls = @(
  "$BASE/api/download/$jobId`?format=excel",
  "$BASE/api/download/$jobId`?format=pdf",
  "$BASE/api/download/$jobId/formwork",
  "$BASE/api/download/$jobId/boq`?format=excel",
  "$BASE/api/download/$jobId/boq`?format=pdf"
)
foreach ($url in $downloadUrls) {
  $r = Invoke-WebRequest -Uri $url -UseBasicParsing
  Write-Host ("   HTTP {0}  {1} bytes  {2}" -f $r.StatusCode, $r.Content.Length, $url)
}

if ($rows -and $rows.Count -gt 0) {
  Write-Host "7) Generating IPC..." -ForegroundColor Cyan
  $first = $rows[0]
  $body = @{ certificate_number=1; period_start='2026-01-01'; period_end='2026-01-31';
             contractor='ABC'; executed=@{ $first.item_code = $first.quantity } } | ConvertTo-Json
  $r = Invoke-WebRequest "$BASE/api/ipc/$jobId" -Method Post -Body $body -ContentType application/json -UseBasicParsing
  Write-Host ("   HTTP {0}  {1} bytes (PDF)" -f $r.StatusCode, $r.Content.Length)
}

Write-Host ''
Write-Host '============================================================' -ForegroundColor Green
Write-Host 'Open these in your browser:' -ForegroundColor Green
Write-Host "  Preview : $BASE/api/preview/$jobId"
Write-Host "  3D view : $BASE/api/3d/$jobId" + '?subject=combined'
Write-Host "  Swagger : $BASE/docs"
Write-Host 'Files in:' -ForegroundColor Green
Write-Host "  outputs\$jobId\  (bbs.xlsx, formwork.xlsx, boq.xlsx, ipc_1.pdf, 3d_*.html, 3d_*.gltf)"
Write-Host '============================================================' -ForegroundColor Green

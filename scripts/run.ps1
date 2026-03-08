#!/usr/bin/env pwsh
# run.ps1 — Windows PowerShell equivalent of run.sh
# Requires: Podman Desktop for Windows (https://podman-desktop.io)
$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $PSScriptRoot

Set-Location $ProjectDir

# Tear down any existing pod (idempotent)
podman pod stop real-estate-agent-pod 2>$null
podman pod rm   real-estate-agent-pod 2>$null

if (-not (Test-Path ".env")) {
    Write-Error "Error: .env file not found. Copy .env.example to .env and fill in secrets."
    exit 1
}

# Load .env into current process environment
Get-Content ".env" | ForEach-Object {
    if ($_ -match "^\s*([^#=]+?)\s*=\s*(.*)\s*$") {
        [System.Environment]::SetEnvironmentVariable($Matches[1], $Matches[2], "Process")
    }
}

# Auto-extract GitHub token from Windows Credential Manager if not set in .env
if (-not $env:GITHUB_TOKEN) {
    try {
        # Try Windows Credential Manager (requires CredentialManager module: Install-Module CredentialManager)
        $cred = Get-StoredCredential -Target "api.github.com" -ErrorAction SilentlyContinue
        if ($cred) {
            $env:GITHUB_TOKEN = $cred.GetNetworkCredential().Password
            Write-Host "Auto-extracted GitHub token from Windows Credential Manager"
        }
    } catch {
        # Module not installed — GITHUB_TOKEN must be set manually in .env
    }
}

# Build combined manifest
$ManifestTmp = [System.IO.Path]::GetTempFileName() + ".yaml"

$PodYaml = Get-Content "pod.yaml" -Raw
$PodYaml = $PodYaml -replace "~", $env:USERPROFILE
$PodYaml = $PodYaml -replace "path: \./", "path: $($ProjectDir -replace '\\','/')/"

$LlmBackend    = if ($env:LLM_BACKEND)    { $env:LLM_BACKEND }    else { "claude" }
$GithubToken   = if ($env:GITHUB_TOKEN)   { $env:GITHUB_TOKEN }   else { "" }
$CopilotModel  = if ($env:COPILOT_MODEL)  { $env:COPILOT_MODEL }  else { "gpt-4o" }

$SecretYaml = @"
apiVersion: v1
kind: Secret
metadata:
  name: agent-secrets
stringData:
  telegram_bot_token: "$($env:TELEGRAM_BOT_TOKEN)"
  telegram_chat_id: "$($env:TELEGRAM_CHAT_ID)"
  yad2_city_ids: "$($env:YAD2_CITY_IDS)"
  llm_backend: "$LlmBackend"
  github_token: "$GithubToken"
  copilot_model: "$CopilotModel"
"@

"$SecretYaml`n---`n$PodYaml" | Set-Content $ManifestTmp

New-Item -ItemType Directory -Force -Path "data" | Out-Null

Write-Host "Starting pod..."
podman play kube $ManifestTmp

Remove-Item $ManifestTmp -Force

Write-Host "Pod started. Logs: podman logs -f real-estate-agent-pod-agent"

param([string]$HostExe = (Join-Path $PSScriptRoot 'dist\calctranslator_native_host.exe'))
$ErrorActionPreference = 'Stop'
if (!(Test-Path $HostExe)) { throw "Host executable not found: $HostExe. Run build_host.bat first." }
$hostPath = (Resolve-Path $HostExe).Path
$manifest = Join-Path $PSScriptRoot 'org.example.calctranslator_bridge.json'
@{
  name = 'org.example.calctranslator_bridge'
  description = 'CalcTranslator Firefox bridge'
  path = $hostPath
  type = 'stdio'
  allowed_extensions = @('calctranslator-browser@local')
} | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 $manifest
$key = 'HKCU:\Software\Mozilla\NativeMessagingHosts\org.example.calctranslator_bridge'
New-Item -Path $key -Force | Out-Null
Set-Item -Path $key -Value $manifest
Write-Host "Registered Firefox Native Messaging Host: $manifest"

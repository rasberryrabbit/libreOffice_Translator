$key = 'HKCU:\Software\Mozilla\NativeMessagingHosts\org.example.calctranslator_bridge'
if (Test-Path $key) { Remove-Item $key -Recurse -Force }
Write-Host 'CalcTranslator Native Messaging Host registration removed.'

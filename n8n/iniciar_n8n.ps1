# Inicia n8n en tu compu con la hora argentina.
# Si vas a usar el bot de Telegram, pegá la dirección https que te da ngrok.
$env:GENERIC_TIMEZONE = "America/Argentina/Buenos_Aires"
$env:TZ = "America/Argentina/Buenos_Aires"
$url = Read-Host "Pegá la dirección https de ngrok, o apretá Enter si no vas a usar Telegram"
if ($url) { $env:WEBHOOK_URL = $url.Trim().TrimEnd('/') + '/' }
Write-Host "Abriendo n8n. Cuando diga que está listo, entrá a http://localhost:5678"
npx n8n

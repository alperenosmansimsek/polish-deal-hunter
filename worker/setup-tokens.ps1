# Token'ları gizlice sorar ve gereken her yere işler:
#   - Cloudflare Worker: BOT_TOKEN, GITHUB_TOKEN, WEBHOOK_SECRET (yeniden üretilir)
#   - GitHub repo secret: TELEGRAM_BOT_TOKEN (taramaların Telegram'a yazabilmesi için)
#   - Telegram: webhook adresi + komut menüsü
# Çalıştır:  powershell -ExecutionPolicy Bypass -File worker\setup-tokens.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$WorkerUrl = "https://dealhunter-bot.polishdeals-a676.workers.dev"
$Repo = "alperenosmansimsek/polish-deal-hunter"

function Read-Secret($prompt) {
    $s = Read-Host -AsSecureString $prompt
    $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b).Trim() }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
}


$bot = Read-Secret "Telegram bot token (BotFather)"
if ($bot -notmatch '^\d+:[\w-]{30,}$') { throw "Bu bir bot token'ına benzemiyor (örn 123456:ABC...)" }
$me = Invoke-RestMethod "https://api.telegram.org/bot$bot/getMe"
Write-Host "  Telegram: @$($me.result.username) doğrulandı"

$gh = Read-Secret "GitHub fine-grained token (github_pat_...)"
$headers = @{ Authorization = "Bearer $gh"; "User-Agent" = "dealhunter-setup"; Accept = "application/vnd.github+json" }
Invoke-RestMethod "https://api.github.com/repos/$Repo/actions/workflows" -Headers $headers | Out-Null
Write-Host "  GitHub: token $Repo reposunu görebiliyor"

$hook = -join ((1..48) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })

$tmp = Join-Path $env:TEMP "dealhunter-secrets-$PID.json"
try {
    $json = @{ BOT_TOKEN = $bot; GITHUB_TOKEN = $gh; WEBHOOK_SECRET = $hook } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($tmp, $json, (New-Object Text.UTF8Encoding $false))
    npx wrangler secret bulk $tmp | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "wrangler secret bulk başarısız" }
} finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
Write-Host "  Cloudflare: BOT_TOKEN, GITHUB_TOKEN, WEBHOOK_SECRET kaydedildi"

gh secret set TELEGRAM_BOT_TOKEN -R $Repo --body $bot
if ($LASTEXITCODE -ne 0) { throw "gh secret set başarısız" }
Write-Host "  GitHub: TELEGRAM_BOT_TOKEN kaydedildi"

$env:BOT_TOKEN = $bot; $env:WEBHOOK_SECRET = $hook; $env:WORKER_URL = $WorkerUrl
node set-webhook.mjs
if ($LASTEXITCODE -ne 0) { throw "webhook kurulamadı" }
Remove-Item Env:BOT_TOKEN, Env:WEBHOOK_SECRET, Env:WORKER_URL

Write-Host ""
Write-Host "Tamam! Telegram grubunun General konusuna /new yaz." -ForegroundColor Green

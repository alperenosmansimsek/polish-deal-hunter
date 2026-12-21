# Asks for the tokens without echoing them and stores them wherever they are needed:
#   - Cloudflare Worker: BOT_TOKEN, GITHUB_TOKEN, WEBHOOK_SECRET (regenerated)
#   - GitHub repo secret: TELEGRAM_BOT_TOKEN (so the scans can post to Telegram)
#   - Telegram: webhook URL + command menu
# Run:  powershell -ExecutionPolicy Bypass -File worker\setup-tokens.ps1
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
if ($bot -notmatch '^\d+:[\w-]{30,}$') { throw "This does not look like a bot token (e.g. 123456:ABC...)" }
$me = Invoke-RestMethod "https://api.telegram.org/bot$bot/getMe"
Write-Host "  Telegram: @$($me.result.username) verified"

$gh = Read-Secret "GitHub fine-grained token (github_pat_...)"
$headers = @{ Authorization = "Bearer $gh"; "User-Agent" = "dealhunter-setup"; Accept = "application/vnd.github+json" }
Invoke-RestMethod "https://api.github.com/repos/$Repo/actions/workflows" -Headers $headers | Out-Null
Write-Host "  GitHub: token can see the $Repo repo"

$hookBytes = New-Object byte[] 24
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($hookBytes)   # cryptographically secure
$hook = -join ($hookBytes | ForEach-Object { '{0:x2}' -f $_ })

$tmp = Join-Path $env:TEMP "dealhunter-secrets-$PID.json"
try {
    $json = @{ BOT_TOKEN = $bot; GITHUB_TOKEN = $gh; WEBHOOK_SECRET = $hook } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($tmp, $json, (New-Object Text.UTF8Encoding $false))
    npx wrangler secret bulk $tmp | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "wrangler secret bulk failed" }
} finally { Remove-Item $tmp -ErrorAction SilentlyContinue }
Write-Host "  Cloudflare: BOT_TOKEN, GITHUB_TOKEN, WEBHOOK_SECRET saved"

gh secret set TELEGRAM_BOT_TOKEN -R $Repo --body $bot
if ($LASTEXITCODE -ne 0) { throw "gh secret set failed" }
Write-Host "  GitHub: TELEGRAM_BOT_TOKEN saved"

$env:BOT_TOKEN = $bot; $env:WEBHOOK_SECRET = $hook; $env:WORKER_URL = $WorkerUrl
node set-webhook.mjs
if ($LASTEXITCODE -ne 0) { throw "webhook setup failed" }
Remove-Item Env:BOT_TOKEN, Env:WEBHOOK_SECRET, Env:WORKER_URL

Write-Host ""
Write-Host "Done! Write /new in the General topic of the Telegram group." -ForegroundColor Green

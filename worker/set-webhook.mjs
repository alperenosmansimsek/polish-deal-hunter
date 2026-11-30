// Telegram'a Worker adresini bildirir ve komut menüsünü ayarlar.
//   BOT_TOKEN=... WEBHOOK_SECRET=... WORKER_URL=https://dealhunter-bot.<hesap>.workers.dev node set-webhook.mjs
const { BOT_TOKEN, WEBHOOK_SECRET, WORKER_URL } = process.env;
if (!BOT_TOKEN || !WEBHOOK_SECRET || !WORKER_URL) {
  console.error("BOT_TOKEN, WEBHOOK_SECRET ve WORKER_URL gerekli");
  process.exit(1);
}
async function call(method, params) {
  const r = await fetch(`https://api.telegram.org/bot${BOT_TOKEN}/${method}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params),
  });
  const d = await r.json();
  console.log(method, d.ok ? "OK" : d.description);
  if (!d.ok) process.exit(1);
}
await call("setWebhook", { url: WORKER_URL, secret_token: WEBHOOK_SECRET, allowed_updates: ["message"], drop_pending_updates: true });
await call("setMyCommands", { commands: [
  { command: "new", description: "Yeni takip botu oluştur" },
  { command: "liste", description: "Takipleri listele" },
  { command: "tara", description: "(kanal içinde) şimdi tara" },
  { command: "filtre", description: "(kanal içinde) filtreleri göster" },
  { command: "durdur", description: "(kanal içinde) takibi durdur" },
  { command: "devam", description: "(kanal içinde) takibe devam et" },
  { command: "sil", description: "(kanal içinde) takibi sil" },
  { command: "iptal", description: "Yarım kalan soruları iptal et" },
] });

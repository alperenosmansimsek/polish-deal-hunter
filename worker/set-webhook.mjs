// Tells Telegram the Worker URL and sets up the command menu.
//   BOT_TOKEN=... WEBHOOK_SECRET=... WORKER_URL=https://dealhunter-bot.<account>.workers.dev node set-webhook.mjs
const { BOT_TOKEN, WEBHOOK_SECRET, WORKER_URL } = process.env;
if (!BOT_TOKEN || !WEBHOOK_SECRET || !WORKER_URL) {
  console.error("BOT_TOKEN, WEBHOOK_SECRET and WORKER_URL are required");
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
  { command: "new", description: "Create a new deal tracker" },
  { command: "liste", description: "List subscriptions" },
  { command: "tara", description: "(inside a topic) scan now" },
  { command: "filtre", description: "(inside a topic) show filters" },
  { command: "durdur", description: "(inside a topic) pause the subscription" },
  { command: "devam", description: "(inside a topic) resume the subscription" },
  { command: "sil", description: "(inside a topic) delete the subscription" },
  { command: "iptal", description: "Cancel the unfinished questions" },
] });

// Telegram wizard bot (Cloudflare Worker, webhook).
//
// In the group's General topic:  /new (or /yeni)  ->  6 questions, one by one  ->  summary + "evet"
//   -> a new forum topic is created ("Kurtka | The North Face, Columbia | M, L | max 900")
//   -> the filters are committed to GitHub as subscriptions/<chat>_<topic>.json
//   -> the GitHub Actions scan is started for that topic (later: 3 times a day by schedule)
// Inside a deal topic:  /tara (scan now)  /durdur  /devam  /sil  /filtre      Anywhere: /liste  /iptal
//
// Bindings (wrangler.toml): KV namespace STATE; vars GITHUB_REPO, GITHUB_BRANCH, ALLOWED_CHAT_IDS;
// secrets BOT_TOKEN, GITHUB_TOKEN, WEBHOOK_SECRET.
import VOCAB from "./vocab.json" with { type: "json" };

const STEPS = ["keyword", "brands", "genders", "sizes", "colors", "price", "confirm"];
const WORKFLOW = "daily.yml";
const STATE_TTL = 60 * 60 * 24; // an unfinished wizard expires after a day

// ------------------------------------------------------------------ text helpers (mirror text.py)
const PL_MAP = { "ł": "l", "ą": "a", "ć": "c", "ę": "e", "ń": "n", "ó": "o", "ś": "s", "ź": "z", "ż": "z",
  "ı": "i", "ş": "s", "ğ": "g", "ç": "c", "ö": "o", "ü": "u", "ß": "ss" };

export function fold(text) {
  if (!text) return "";
  let t = String(text).toLowerCase().replace(/[łąćęńóśźżışğçöüß]/g, (c) => PL_MAP[c] || c);
  t = t.normalize("NFKD").replace(/[̀-ͯ]/g, "");
  return t.replace(/\s+/g, " ").trim();
}
export const isAll = (a) => VOCAB.all_words.includes(fold(a || ""));
export const splitList = (a) => String(a || "").split(/[,;\n/|]+/).map((s) => s.trim()).filter(Boolean);

export function parseGenders(answer) {
  if (isAll(answer)) return [];
  const out = [];
  const items = splitList(String(answer).replace(/ ve /g, ",").replace(/ i /g, ",").replace(/ and /g, ","));
  for (const item of items) {
    const f = fold(item);
    for (const [g, words] of Object.entries(VOCAB.genders)) {
      if (words.includes(f) || words.some((w) => w.length > 3 && f.startsWith(w))) {
        if (!out.includes(g)) out.push(g);
      }
    }
  }
  return out;
}

export function parseColors(answer) {
  if (isAll(answer)) return [];
  const out = [];
  for (const item of splitList(answer)) {
    const f = fold(item);
    for (const [canon, stems] of Object.entries(VOCAB.colors)) {
      if (f === canon || stems.some((s) => f.startsWith(s))) {
        if (!out.includes(canon)) out.push(canon);
        break;
      }
    }
  }
  return out;
}

export function parsePrice(answer) {
  if (isAll(answer)) return [null, null];
  const f = fold(answer).replace(/zl|pln/g, "");
  const nums = (f.match(/\d+(?:[.,]\d+)?/g) || []).map((n) => parseFloat(n.replace(",", ".")));
  if (!nums.length) return [null, null];
  if (nums.length >= 2) return [Math.min(nums[0], nums[1]), Math.max(nums[0], nums[1])];
  if (/\b(min|od|en az|from|above|ustu|uzeri)\b|\+$|>/.test(f)) return [nums[0], null];
  return [null, nums[0]];
}

const canonicalProduct = (kw) => VOCAB.products[fold(kw)] || null;
const show = (v) => (isAll(v) ? "hepsi" : String(v).trim());
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

export function priceLabel(answer) {
  const [lo, hi] = parsePrice(answer);
  if (lo != null && hi != null) return `${lo}-${hi} PLN`;
  if (hi != null) return `${hi} PLN`;
  if (lo != null) return `${lo}+ PLN`;
  return "";
}

// Topic name like the existing ones: "Kurtka | The North Face, | 250.0 PLN" (max 128 chars)
export function topicName(a) {
  const parts = [cap(a.keyword.trim())];
  if (!isAll(a.brands)) parts.push(splitList(a.brands).join(", "));
  if (!isAll(a.sizes)) parts.push(splitList(a.sizes).join(", "));
  const p = priceLabel(a.price);
  if (p) parts.push(p);
  const name = parts.join(" | ");
  return name.length > 128 ? name.slice(0, 125) + "..." : name;
}

export function summary(a) {
  return [
    "📋 <b>Özet</b>",
    `Ürün: ${esc(a.keyword)}`,
    `Marka: ${esc(show(a.brands))}`,
    `Cinsiyet: ${esc(show(a.genders))}`,
    `Beden: ${esc(show(a.sizes))}`,
    `Renk: ${esc(show(a.colors))}`,
    `Fiyat: ${esc(priceLabel(a.price) || "hepsi")}`,
  ].join("\n");
}

// ------------------------------------------------------------------ wizard (mirror wizard.py)
export const QUESTIONS = {
  keyword: "1️⃣ Hangi ürünü arıyorsun? (Örn: kurtka, buty, plecak)",
  genders: "3️⃣ Cinsiyet/Kategori nedir? (Örn: meskie, damskie, unisex veya hepsi)",
  sizes: "4️⃣ Beden / Numara nedir? (Örn: M, L veya 43, 44 ya da hepsi)",
  colors: "5️⃣ Renk nedir? (Örn: czarny, czerwony veya hepsi)",
  price: "6️⃣ Fiyat aralığı? (Örn: max 200, 100-300 veya hepsi)",
};

function brandQuestion(keyword) {
  let q = "2️⃣ Markalar neler? (Virgülle ayırabilirsin, örn: Nike, Adidas, Salomon veya hepsi)";
  const sugg = VOCAB.popular_brands[canonicalProduct(keyword)] || [];
  if (sugg.length) q += "\nPopüler markalar:\n" + sugg.map((b) => `• ${b}`).join("\n");
  return q;
}

const YES = ["evet", "e", "yes", "y", "tak", "ok", "tamam", "onay", "onayla"];

/** Pure state machine: (state, text) -> {state, reply, done, confirmed} */
export function wizardStep(state, text) {
  text = String(text || "").trim();
  const a = state.answers;
  const step = STEPS[state.step];
  const next = (reply) => ({ state: { ...state, step: state.step + 1 }, reply, done: false });
  const again = (reply) => ({ state, reply, done: false });
  switch (step) {
    case "keyword":
      if (!text || isAll(text)) return again("Lütfen bir ürün yaz (örn: kurtka).");
      a.keyword = text;
      return next(brandQuestion(text));
    case "brands":
      a.brands = text || "hepsi";
      return next(QUESTIONS.genders);
    case "genders":
      if (!parseGenders(text).length && !isAll(text)) return again("Anlayamadım. meskie / damskie / unisex / dzieciece veya hepsi yaz.");
      a.genders = text;
      return next(QUESTIONS.sizes);
    case "sizes":
      a.sizes = text || "hepsi";
      return next(QUESTIONS.colors);
    case "colors":
      if (!parseColors(text).length && !isAll(text)) return again("Rengi tanıyamadım. Örn: czarny, biały, niebieski, zielony… veya hepsi.");
      a.colors = text;
      return next(QUESTIONS.price);
    case "price": {
      const [lo, hi] = parsePrice(text);
      if (lo == null && hi == null && !isAll(text)) return again("Fiyatı anlayamadım. Örn: 200 (en fazla), 100-300 veya hepsi.");
      a.price = text;
      return next(summary(a) + "\n\n✅ Onaylıyor musun? (evet / hayır)");
    }
    case "confirm":
      if (YES.includes(fold(text))) return { state, reply: "", done: true, confirmed: true };
      return { state, reply: "❌ İptal edildi. Baştan başlamak için /new yaz.", done: true, confirmed: false };
  }
  return { state, reply: "", done: true, confirmed: false };
}

// ------------------------------------------------------------------ Telegram / GitHub clients
async function tg(env, method, params) {
  const r = await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params),
  });
  const data = await r.json();
  if (!data.ok) throw new Error(`${method}: ${data.description}`);
  return data.result;
}

function say(env, msg, text, extra = {}) {
  return tg(env, "sendMessage", {
    chat_id: msg.chat.id, message_thread_id: msg.is_topic_message ? msg.message_thread_id : undefined,
    text, parse_mode: "HTML", link_preview_options: { is_disabled: true }, ...extra,
  });
}

const b64 = (s) => btoa(String.fromCharCode(...new TextEncoder().encode(s)));
const unb64 = (s) => new TextDecoder().decode(Uint8Array.from(atob(s.replace(/\n/g, "")), (c) => c.charCodeAt(0)));

async function gh(env, path, init = {}) {
  const r = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json",
      "User-Agent": "dealhunter-bot", "X-GitHub-Api-Version": "2022-11-28", ...(init.headers || {}) },
  });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`GitHub ${init.method || "GET"} ${path}: ${r.status} ${await r.text()}`);
  return r.status === 204 ? {} : r.json();
}

const subPath = (chatRef) => `subscriptions/${chatRef.replace(":", "_")}.json`;
const branch = (env) => env.GITHUB_BRANCH || "main";

async function readSub(env, chatRef) {
  const f = await gh(env, `/contents/${subPath(chatRef)}?ref=${branch(env)}`);
  return f ? { sha: f.sha, data: JSON.parse(unb64(f.content)) } : null;
}

async function writeSub(env, chatRef, data, sha, message) {
  return gh(env, `/contents/${subPath(chatRef)}`, {
    method: "PUT",
    body: JSON.stringify({ message, content: b64(JSON.stringify(data, null, 2) + "\n"), branch: branch(env), sha }),
  });
}

async function deleteSub(env, chatRef, sha) {
  return gh(env, `/contents/${subPath(chatRef)}`, {
    method: "DELETE", body: JSON.stringify({ message: `bot: remove ${chatRef}`, sha, branch: branch(env) }),
  });
}

async function listSubs(env) {
  const files = (await gh(env, `/contents/subscriptions?ref=${branch(env)}`)) || [];
  const out = [];
  for (const f of files.filter((f) => f.name.endsWith(".json"))) {
    const s = await gh(env, `/contents/${f.path}?ref=${branch(env)}`);
    if (s) out.push(JSON.parse(unb64(s.content)));
  }
  return out;
}

function startScan(env, chatRef) {
  return gh(env, `/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST", body: JSON.stringify({ ref: branch(env), inputs: { sub: chatRef } }),
  });
}

// ------------------------------------------------------------------ backup schedule
// GitHub's own cron (daily.yml) is best-effort and sometimes skips a slot entirely. The Worker's
// cron fires ~1.5 h after each GitHub slot; if no scan was started in that window (by schedule,
// /tara or anything else), it starts a full scan itself.
export const BACKUP_WINDOW_MS = 100 * 60 * 1000;

export async function backupScan(env, now = Date.now()) {
  const since = new Date(now - BACKUP_WINDOW_MS).toISOString();
  const res = await gh(env, `/actions/workflows/${WORKFLOW}/runs?per_page=10`);
  const runs = (res && res.workflow_runs) || [];
  const recent = runs.find((r) => r.created_at >= since || r.status === "queued" || r.status === "in_progress");
  if (recent) {
    console.log(`backup: skip, run ${recent.id} (${recent.event}, ${recent.status}) at ${recent.created_at}`);
    return false;
  }
  console.log("backup: no scan since " + since + ", starting one");
  await startScan(env, "");
  return true;
}

// ------------------------------------------------------------------ update handling
const stateKey = (msg) => `wiz:${msg.chat.id}:${msg.from.id}`;

function allowed(env, msg) {
  const ids = String(env.ALLOWED_CHAT_IDS || "").split(",").map((s) => s.trim()).filter(Boolean);
  return !ids.length || ids.includes(String(msg.chat.id));
}

function command(text) {
  const m = /^\/([a-z_]+)(@\w+)?(?:\s|$)/i.exec(text || "");
  return m ? m[1].toLowerCase() : null;
}

async function finishWizard(env, msg, answers) {
  const name = topicName(answers);
  let chatRef = String(msg.chat.id);
  let threadId;
  if (msg.chat.is_forum) {
    const topic = await tg(env, "createForumTopic", { chat_id: msg.chat.id, name });
    threadId = topic.message_thread_id;
    chatRef += `:${threadId}`;
  }
  await writeSub(env, chatRef, { id: chatRef, title: name, answers, active: true,
    created_at: new Date().toISOString() }, undefined, `bot: new subscription ${name}`);
  const welcome = `🎯 <b>Filtreleriniz Alındı!</b> (Takip başladı)\n\n${summary(answers)}\n\n` +
    "🔎 İlk tarama şimdi başlıyor, sonra günde 3 kez taranacak. Yeni ürünler bu kanala gelecek.\n" +
    "Komutlar: /tara · /durdur · /devam · /filtre · /sil";
  await tg(env, "sendMessage", { chat_id: msg.chat.id, message_thread_id: threadId, text: welcome, parse_mode: "HTML" });
  if (threadId) await say(env, msg, `✅ Yeni kanal açıldı: <b>${esc(name)}</b>`);
  try {
    await startScan(env, chatRef);
  } catch (e) {
    await tg(env, "sendMessage", { chat_id: msg.chat.id, message_thread_id: threadId,
      text: `⚠️ İlk tarama başlatılamadı (${esc(e.message).slice(0, 200)}). Planlı taramada çalışacak.`, parse_mode: "HTML" });
  }
}

async function topicCommand(env, msg, cmd) {
  if (!msg.is_topic_message) return say(env, msg, "Bu komutu ilgili ürün kanalının içinde yaz.");
  const chatRef = `${msg.chat.id}:${msg.message_thread_id}`;
  const sub = await readSub(env, chatRef);
  if (!sub) return say(env, msg, "Bu kanala bağlı bir takip yok. Yeni takip için General'da /new yaz.");
  if (cmd === "filtre") return say(env, msg, summary(sub.data.answers) + (sub.data.active ? "" : "\n\n⏸ Durdurulmuş"));
  if (cmd === "tara") {
    await startScan(env, chatRef);
    return say(env, msg, "🔎 Tarama başlatıldı, bulunan yeni ürünler birkaç dakika içinde burada.");
  }
  if (cmd === "durdur" || cmd === "devam") {
    sub.data.active = cmd === "devam";
    await writeSub(env, chatRef, sub.data, sub.sha, `bot: ${cmd} ${chatRef}`);
    return say(env, msg, cmd === "devam" ? "▶️ Takip devam ediyor." : "⏸ Takip durduruldu. Tekrar başlatmak için /devam.");
  }
  if (cmd === "sil") {
    await deleteSub(env, chatRef, sub.sha);
    await say(env, msg, "🗑 Takip silindi.");
    try { await tg(env, "closeForumTopic", { chat_id: msg.chat.id, message_thread_id: msg.message_thread_id }); } catch (_) {}
  }
}

export async function handleUpdate(update, env) {
  const msg = update.message;
  if (!msg || !msg.text || !msg.from || msg.from.is_bot) return;
  if (!allowed(env, msg)) return;
  const cmd = command(msg.text);
  const key = stateKey(msg);

  if (cmd === "new" || cmd === "yeni" || cmd === "start") {
    const state = { step: 0, answers: {}, thread: msg.message_thread_id || null };
    await env.STATE.put(key, JSON.stringify(state), { expirationTtl: STATE_TTL });
    return say(env, msg, "🆕 Yeni takip botu oluşturuyoruz.\n\n" + QUESTIONS.keyword);
  }
  if (cmd === "iptal" || cmd === "cancel") {
    await env.STATE.delete(key);
    return say(env, msg, "❌ İptal edildi.");
  }
  if (cmd === "liste" || cmd === "list") {
    const subs = await listSubs(env);
    if (!subs.length) return say(env, msg, "Henüz takip yok. /new ile oluştur.");
    return say(env, msg, "📋 <b>Takipler</b>\n" + subs.map((s) => `${s.active ? "▶️" : "⏸"} ${esc(s.title)}`).join("\n"));
  }
  if (["tara", "durdur", "devam", "sil", "filtre"].includes(cmd)) return topicCommand(env, msg, cmd);
  if (cmd) return; // unknown command (maybe for another bot)

  // a normal message: is this user in the middle of a wizard here?
  const raw = await env.STATE.get(key);
  if (!raw) return;
  const state = JSON.parse(raw);
  if ((msg.message_thread_id || null) !== state.thread) return; // answered in another topic
  const r = wizardStep(state, msg.text);
  if (!r.done) {
    await env.STATE.put(key, JSON.stringify(r.state), { expirationTtl: STATE_TTL });
    return say(env, msg, r.reply);
  }
  await env.STATE.delete(key);
  if (!r.confirmed) return say(env, msg, r.reply);
  try {
    await finishWizard(env, msg, r.state.answers);
  } catch (e) {
    await say(env, msg, `⚠️ Oluşturulamadı: ${esc(e.message).slice(0, 300)}\n` +
      "Botun grupta yönetici olduğundan ve 'Konuları yönet' izni olduğundan emin ol, sonra /new ile tekrar dene.");
  }
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST") return new Response("dealhunter bot is running");
    if (env.WEBHOOK_SECRET && request.headers.get("X-Telegram-Bot-Api-Secret-Token") !== env.WEBHOOK_SECRET) {
      return new Response("forbidden", { status: 403 });
    }
    let update;
    try {
      update = await request.json();
    } catch {
      return new Response("bad request", { status: 400 });
    }
    try {
      await handleUpdate(update, env);
    } catch (e) {
      console.error("update failed", e && e.stack ? e.stack : e);
    }
    return new Response("ok"); // always 200, otherwise Telegram retries the same update forever
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(backupScan(env, event.scheduledTime));
  },
};

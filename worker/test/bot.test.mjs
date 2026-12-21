import { test } from "node:test";
import assert from "node:assert/strict";
import { handleUpdate, wizardStep, topicName, parseGenders, parseColors, parsePrice, fold, backupScan, secretOk } from "../src/index.js";
import worker from "../src/index.js";

function setupRuns(runs) {
  const calls = [];
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url: String(url), method: init.method || "GET", body: init.body ? JSON.parse(init.body) : null });
    if (String(url).includes("/runs")) return new Response(JSON.stringify({ workflow_runs: runs }), { status: 200 });
    if (String(url).includes("/dispatches")) return new Response(null, { status: 204 });
    throw new Error("unexpected " + url);
  };
  const env = { GITHUB_TOKEN: "G", GITHUB_REPO: "me/deals", GITHUB_BRANCH: "main" };
  return { calls, env };
}

const NOW = Date.parse("2026-12-01T09:00:00Z");

test("backup scan starts a full scan when GitHub skipped the slot", async () => {
  const { calls, env } = setupRuns([
    { id: 1, event: "workflow_dispatch", status: "completed", created_at: "2026-12-01T01:34:54Z" },
  ]);
  assert.equal(await backupScan(env, NOW), true);
  const d = calls.find((c) => c.url.endsWith("/actions/workflows/daily.yml/dispatches"));
  assert.deepEqual(d.body, { ref: "main", inputs: { sub: "" } });
});

test("backup scan does nothing when a scan already ran or is running", async () => {
  for (const run of [
    { id: 2, event: "schedule", status: "completed", created_at: "2026-12-01T07:41:00Z" },
    { id: 3, event: "workflow_dispatch", status: "in_progress", created_at: "2026-12-01T04:00:00Z" },
  ]) {
    const { calls, env } = setupRuns([run]);
    assert.equal(await backupScan(env, NOW), false);
    assert.ok(!calls.some((c) => c.url.includes("/dispatches")));
  }
});

function setup({ forum = true } = {}) {
  const kv = new Map();
  const calls = [];
  const files = new Map();
  globalThis.fetch = async (url, init = {}) => {
    const body = init.body ? JSON.parse(init.body) : null;
    calls.push({ url: String(url), method: init.method || "GET", body });
    const json = (o, status = 200) => new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });
    if (String(url).startsWith("https://api.telegram.org/")) {
      if (url.endsWith("/createForumTopic")) return json({ ok: true, result: { message_thread_id: 77, name: body.name } });
      return json({ ok: true, result: { message_id: 1 } });
    }
    const m = /repos\/me\/deals(\/.*)$/.exec(url);
    const path = m[1].split("?")[0];
    if (path.startsWith("/contents/subscriptions/")) {
      const name = path.replace("/contents/", "");
      if ((init.method || "GET") === "PUT") { files.set(name, body); return json({ content: { sha: "s1" } }); }
      if (init.method === "DELETE") { files.delete(name); return json({}); }
      const f = files.get(name);
      return f ? json({ sha: "s1", content: f.content }) : json({ message: "Not Found" }, 404);
    }
    if (path === "/contents/subscriptions") return json([...files.keys()].map((n) => ({ name: n.split("/")[1], path: n })));
    if (path.includes("/dispatches")) return new Response(null, { status: 204 });
    throw new Error("unexpected " + url);
  };
  const env = {
    BOT_TOKEN: "T", GITHUB_TOKEN: "G", GITHUB_REPO: "me/deals", GITHUB_BRANCH: "main",
    STATE: { get: async (k) => kv.get(k) ?? null, put: async (k, v) => kv.set(k, v), delete: async (k) => kv.delete(k) },
  };
  const send = (text, extra = {}) => handleUpdate({ message: { message_id: 1, text, from: { id: 5 },
    chat: { id: -100123, type: "supergroup", is_forum: forum }, ...extra } }, env);
  const sent = () => calls.filter((c) => c.url.endsWith("/sendMessage")).map((c) => c.body.text);
  return { kv, calls, files, env, send, sent };
}

test("full wizard creates a topic, commits filters and starts a scan", async () => {
  const t = setup();
  await t.send("/new@alperen_deals_bot");
  for (const a of ["kurtka", "The North Face, Columbia", "meskie, unisex", "M, L", "hepsi", "max 900"]) await t.send(a);
  assert.match(t.sent().at(-1), /Confirm\?/);
  assert.match(t.sent().at(-1), /Price: 900 PLN/);
  await t.send("evet");
  const topic = t.calls.find((c) => c.url.endsWith("/createForumTopic"));
  assert.equal(topic.body.name, "Kurtka | The North Face, Columbia | M, L | 900 PLN");
  const file = JSON.parse(Buffer.from(t.files.get("subscriptions/-100123_77.json").content, "base64").toString());
  assert.equal(file.id, "-100123:77");
  assert.deepEqual(file.answers, { keyword: "kurtka", brands: "The North Face, Columbia", genders: "meskie, unisex",
    sizes: "M, L", colors: "hepsi", price: "max 900" });
  const welcome = t.calls.find((c) => c.url.endsWith("/sendMessage") && c.body.message_thread_id === 77);
  assert.match(welcome.body.text, /Filters saved/);
  const d = t.calls.find((c) => c.url.includes("/dispatches"));
  assert.deepEqual(d.body, { ref: "main", inputs: { sub: "-100123:77" } });
  assert.equal(t.kv.size, 0);
});

test("brand suggestions, re-asking on bad answers, cancel", async () => {
  const t = setup();
  await t.send("/yeni");
  await t.send("kurtka");
  assert.match(t.sent().at(-1), /Popular brands:\n• The North Face/);
  await t.send("hepsi");
  await t.send("bilmiyorum");
  assert.match(t.sent().at(-1), /I didn't understand/);
  await t.send("kadın");
  assert.match(t.sent().at(-1), /Size\?/);
  await t.send("38");
  await t.send("mavi-yeşilimsi bir şey");   // Turkish 'mavi' (blue) prefix -> blue, accepted
  await t.send("ucuz olsun");
  assert.match(t.sent().at(-1), /didn't understand the price/);
  await t.send("/iptal");
  assert.equal(t.kv.size, 0);
});

test("messages from other users / topics / non-wizard chatter are ignored", async () => {
  const t = setup();
  await t.send("selam");
  assert.equal(t.calls.length, 0);
  await t.send("/new");
  await t.send("kurtka", { from: { id: 99 } });                 // someone else
  await t.send("kurtka", { is_topic_message: true, message_thread_id: 12 }); // another topic
  assert.equal(t.sent().length, 1);
});

test("allowed chat list blocks strangers", async () => {
  const t = setup();
  t.env.ALLOWED_CHAT_IDS = "-100999";
  await t.send("/new");
  assert.equal(t.calls.length, 0);
});

test("topic commands: pause, filters, delete", async () => {
  const t = setup();
  await t.send("/new");
  for (const a of ["buty", "Nike", "hepsi", "43", "czarny", "100-300", "tak"]) await t.send(a);
  const inTopic = { is_topic_message: true, message_thread_id: 77 };
  await t.send("/durdur", inTopic);
  let f = JSON.parse(Buffer.from(t.files.get("subscriptions/-100123_77.json").content, "base64").toString());
  assert.equal(f.active, false);
  await t.send("/filtre", inTopic);
  assert.match(t.sent().at(-1), /Paused/);
  await t.send("/liste");
  assert.match(t.sent().at(-1), /⏸ Buty \| Nike \| 43 \| 100-300 PLN/);
  await t.send("/sil", inTopic);
  assert.equal(t.files.size, 0);
  assert.ok(t.calls.some((c) => c.url.endsWith("/closeForumTopic")));
});

test("private chat (no topics) subscribes the chat itself", async () => {
  const t = setup({ forum: false });
  await t.send("/new");
  for (const a of ["plecak", "hepsi", "hepsi", "hepsi", "hepsi", "hepsi", "evet"]) await t.send(a);
  assert.ok(t.files.has("subscriptions/-100123.json"));
  assert.ok(!t.calls.some((c) => c.url.endsWith("/createForumTopic")));
});

test("parsers mirror the python ones", () => {
  assert.equal(fold("Męskie ŁÓDŹ"), "meskie lodz");
  assert.deepEqual(parseGenders("meskie, unisex"), ["male", "unisex"]);
  assert.deepEqual(parseGenders("kadın"), ["female"]);
  assert.deepEqual(parseColors("czarny, siyah, czerwony"), ["black", "red"]);
  assert.deepEqual(parsePrice("max 200"), [null, 200]);
  assert.deepEqual(parsePrice("100-300 zł"), [100, 300]);
  assert.deepEqual(parsePrice("en az 150"), [150, null]);
  assert.equal(topicName({ keyword: "kurtka", brands: "The North Face", sizes: "hepsi", price: "250" }), "Kurtka | The North Face | 250 PLN");
  assert.equal(wizardStep({ step: 0, answers: {} }, "hepsi").reply, "Please write a product (e.g. kurtka).");
});

test("webhook rejects missing, short or wrong secrets (fail closed)", async () => {
  assert.equal(secretOk(undefined, "x"), false);
  assert.equal(secretOk("short", "short"), false);
  assert.equal(secretOk("a-long-enough-secret-123", "a-long-enough-secret-12"), false);
  assert.equal(secretOk("a-long-enough-secret-123", null), false);
  assert.equal(secretOk("a-long-enough-secret-123", "a-long-enough-secret-123"), true);
  const req = (h) => new Request("https://w/", { method: "POST", headers: h, body: "{}" });
  assert.equal((await worker.fetch(req({}), {})).status, 403);
  assert.equal((await worker.fetch(req({ "X-Telegram-Bot-Api-Secret-Token": "nope" }), { WEBHOOK_SECRET: "a-long-enough-secret-123" })).status, 403);
});

// Reads this browser's AliExpress cookies and sends them to the AliExpress Coins add-on
// (POST <address>/api/login with the panel's token), or copies them for pasting in the panel.
// Only AliExpress cookies are read; only the add-on's address and token are stored.

const DOMAINS = ["aliexpress.com", "aliexpress.us", "aliexpress.ru"];
const LOGIN = ["xman_t", "xman_us_t"];
const $ = (id) => document.getElementById(id);

let conn = null; // {address, token} once connected

// ---- helpers -------------------------------------------------------------

function show(view) {
  for (const v of ["setup", "main", "settings"]) $(`view-${v}`).hidden = v !== view;
  $("go-settings").hidden = view !== "main";
}

function say(box, kind, title, detail = "") {
  const el = $(box);
  el.hidden = !title;
  el.className = `msg ${kind}`;
  el.replaceChildren();
  if (detail) {
    const b = document.createElement("b");
    b.textContent = title;
    el.append(b, detail);
  } else {
    el.textContent = title;
  }
}

function setRow(id, kind, text, small = "") {
  $(id).className = `row ${kind}`;
  const v = $(id).querySelector(".value");
  v.textContent = text;
  if (small) {
    const s = document.createElement("small");
    s.textContent = ` · ${small}`;
    v.append(s);
  }
}

const date = (d) => d.toLocaleDateString(LANG === "pt" ? "pt-BR" : "en", { dateStyle: "medium" });

/** The panel's setup code, "http://host:8100/#token", as {address, token}; null if incomplete. */
function parseCode(text) {
  text = text.trim();
  if (!text.includes("#")) return null;
  try {
    const url = new URL(/^https?:\/\//i.test(text) ? text : `http://${text}`);
    const token = decodeURIComponent(url.hash.slice(1)).trim();
    return token.length >= 16 ? { address: url.origin, token } : null;
  } catch {
    return null;
  }
}

async function aliCookies() {
  const all = await Promise.all(DOMAINS.map((domain) => chrome.cookies.getAll({ domain })));
  const seen = new Set();
  return all.flat().filter((c) => {
    const key = `${c.domain}|${c.path}|${c.name}`;
    return !seen.has(key) && seen.add(key);
  });
}

class AddonError extends Error {}

async function call({ address, token }, path, body) {
  let r;
  try {
    r = await fetch(address + path, {
      method: body === undefined ? "GET" : "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body,
    });
  } catch {
    throw new AddonError(fmt(T.err_unreachable, { addr: address }));
  }
  if (r.status === 401) throw new AddonError(T.err_token);
  if (r.status === 409) throw new AddonError(T.err_busy);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new AddonError(fmt(T.err_other, { e: data.error || `HTTP ${r.status}` }));
  return data;
}

/** Ask Chrome for access to the add-on's address. Must run straight from a click. */
function allow(address) {
  return chrome.permissions.request({ origins: [`${address}/*`] });
}

// ---- main view -----------------------------------------------------------

async function refreshAli() {
  const cookies = await aliCookies();
  const ticket = cookies.find((c) => LOGIN.includes(c.name));
  $("ali-login").hidden = !!ticket;
  if (ticket) {
    const until = ticket.expirationDate ? fmt(T.ali_until, { date: date(new Date(ticket.expirationDate * 1000)) }) : "";
    setRow("ali-row", "ok", T.ali_ok, until);
  } else {
    setRow("ali-row", "bad", T.ali_no);
  }
  return !!ticket;
}

async function refreshHa() {
  setRow("ha-row", "busy", T.ha_checking);
  try {
    await call(conn, "/ping");
    setRow("ha-row", "ok", T.ha_ok, new URL(conn.address).host);
    return true;
  } catch (e) {
    setRow("ha-row", "bad", T.ha_no, new URL(conn.address).host);
    say("main-msg", "bad", e.message);
    return false;
  }
}

async function openMain() {
  show("main");
  say("main-msg", "", "");
  const [ali, ha] = await Promise.all([refreshAli(), refreshHa()]);
  $("send").disabled = !(ali && ha);
  $("copy").disabled = !ali;
}

$("send").onclick = async () => {
  $("send").disabled = true;
  $("send").textContent = T.sending;
  say("main-msg", "busy", T.sending);
  try {
    const r = await call(conn, "/api/login", JSON.stringify(await aliCookies()));
    const until = r.login_expires ? date(new Date(r.login_expires)) : "?";
    say("main-msg", "ok", T.sent, fmt(T.sent_detail, { n: r.imported, date: until }));
  } catch (e) {
    say("main-msg", "bad", e.message);
  } finally {
    $("send").textContent = T.send;
    $("send").disabled = false;
  }
};

$("copy").onclick = async () => {
  await navigator.clipboard.writeText(JSON.stringify(await aliCookies()));
  say("main-msg", "ok", T.copied, T.copied_detail);
};

// ---- setup and settings --------------------------------------------------

async function connect(input, button, box) {
  const next = parseCode($(input).value);
  if (!next) return say(box, "bad", T.err_code);
  if (!(await allow(next.address))) return say(box, "bad", T.err_permission);
  const label = $(button).textContent;
  $(button).disabled = true;
  $(button).textContent = T.connecting;
  say(box, "busy", T.connecting);
  try {
    await call(next, "/ping");
    conn = next;
    await chrome.storage.local.set(conn);
    $(input).value = "";
    await openMain();
  } catch (e) {
    say(box, "bad", e.message);
  } finally {
    $(button).disabled = false;
    $(button).textContent = label;
  }
}

$("connect").onclick = () => connect("code", "connect", "setup-msg");
$("code").onkeydown = (e) => e.key === "Enter" && $("connect").click();
$("save").onclick = () => connect("new-code", "save", "settings-msg");
$("new-code").onkeydown = (e) => e.key === "Enter" && $("save").click();

$("go-settings").onclick = () => {
  $("current-addr").textContent = conn.address;
  say("settings-msg", "", "");
  show("settings");
};
$("settings-back").onclick = openMain;

$("disconnect").onclick = async () => {
  await chrome.permissions.remove({ origins: [`${conn.address}/*`] }).catch(() => {});
  await chrome.storage.local.remove(["address", "token"]);
  conn = null;
  show("setup");
};

const openTutorial = (e) => {
  e?.preventDefault();
  chrome.tabs.create({ url: chrome.runtime.getURL("tutorial.html") });
};
$("go-help").onclick = openTutorial;
document.querySelectorAll(".tutorial-link").forEach((a) => (a.onclick = openTutorial));

// ---- start ---------------------------------------------------------------

translatePage();
chrome.storage.local.get(["address", "token"]).then((saved) => {
  if (saved.address && saved.token) {
    conn = saved;
    openMain();
  } else {
    show("setup");
  }
});

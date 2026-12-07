"""AliExpress coins check-in add-on.

One Chromium profile in /data/profile, always headed inside Xvfb. Login runs it
as a plain browser (streamed over noVNC through ingress); the daily check-in
drives the same binary and profile through Playwright.

  GET  /              status page (ingress panel)
  POST /login/start   open the coins page and expose the screen over noVNC
  POST /login/stop    close the login browser
  GET  /websockify    noVNC websocket <-> x11vnc bridge
  POST /api/collect   run the check-in (HA shell_command / rest_command)
  POST /api/tasks     run only the extra coin tasks; force=<taskId> also tries a
                      skipped game/order/app-only task (never an ad task)
  stdin "collect"     same as /api/collect, via the hassio.addon_stdin action
  stdin "tasks"       same as /api/tasks without force
  POST /api/coupons   apply coupon codes to a product: url=<product link>,
                      codes=<pasted text>; never places an order
  stdin {"coupons": "<pasted text>", "url": "<product link>"}  same, from HA
  POST /login/import  replace the login with cookies pasted in the panel
  POST /login/token   make a new token for the extension

On IMPORT_PORT (off unless mapped in the add-on's Network settings), for the
Chrome extension in extension/; every request needs the panel's token:

  GET  /ping          check the address and token
  POST /api/login     replace the login with the cookies in the body
"""
import asyncio
import collections
import datetime
import glob
import html
import json
import os
import re
import secrets
import shutil
import sqlite3
import string
import subprocess
import tempfile
import time
from contextlib import closing

from aiohttp import ClientSession, WSMsgType, web
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

import coupons
import login_import

DATA = "/data"
PROFILE = f"{DATA}/profile"
COOKIES = f"{PROFILE}/Default/Cookies"
STATUS_FILE = f"{DATA}/status.json"
RUN_FILE = f"{DATA}/last_run.json"
SHOT_FILE = f"{DATA}/last.png"
SEEN_FILE = f"{DATA}/seen_tasks.json"
COUPON_RUN_FILE = f"{DATA}/last_coupons.json"
TOKEN_FILE = f"{DATA}/import_token"
IMPORT_PORT = 8100
PANEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel.html")
COIN_URL = "https://m.aliexpress.com/p/coin-index/index.html"
DISPLAY = ":99"
W, H = 412, 915  # phone-shaped screen so the noVNC view fits a phone
CHROME = sorted(glob.glob("/ms-playwright/chromium-*/chrome-linux/chrome"))[-1]
LOGIN_TIMEOUT = 15 * 60
SENSOR = "sensor.aliexpress_coins"
# Login ticket cookies: set at login with a ~1 year expiry, never refreshed by visits.
LOGIN_COOKIES = ("xman_t", "xman_us_t")


def load_options():
    try:
        with open(f"{DATA}/options.json") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


OPTIONS = load_options()
LOCALE = OPTIONS.get("locale") or "en-US"
EXTRA_TASKS = bool(OPTIONS.get("extra_tasks"))
TIMEZONE = os.environ.get("TZ") or None  # Supervisor passes Home Assistant's time zone
CHROME_ARGS = ["--kiosk", "--no-first-run", f"--lang={LOCALE}", f"--window-size={W},{H}", "--window-position=0,0",
               # The container has no D-Bus or GPU; Chromium logs an ERROR for each try. Fatal ones still show.
               "--log-level=3",
               # No push messaging (GCM) or update checks: they only fail and cost the Pi CPU and memory.
               "--disable-background-networking",
               # Keep WebGL on the software renderer it already falls back to; the silent fallback is going away.
               "--enable-unsafe-swiftshader"]

# Whole-label matches only: the page is full of banners like "Collect, shop and save".
BUTTON_RE = re.compile(r"^\s*((fazer\s+)?check.?in|coletar|resgatar|collect|claim)\s*!?\s*$", re.I)
# Logged-in mobile page after today's check-in: "Today ✓ 10", "Get 15 check-in coins tomorrow!"
DONE_RE = re.compile(r"today\s*✓|hoje\s*✓|check-in coins tomorrow|moedas de check-in amanh", re.I)

# Coin tasks ("Earn more coins") come from task.delivery.query. Type 0 opens a page
# (sometimes to browse it for N seconds) and type 15 is the bonus for the check-in;
# games, orders and app-only tasks use other types.
SAFE_TASK_TYPES = {0, 15}
# Never view or tap ads to earn coins: that is fake ad traffic billed to advertisers.
AD_RE = re.compile(r"sponsor|patrocin|adclick|adpost|recommends\.html", re.I)
# "Earn more >" opens the drawer with the rest of the task list.
EARN_MORE_RE = re.compile(r"^\s*(earn more|ganhe mais)", re.I)
# A task row's reward pill, "+5"; PILL_XPATH finds the row that holds one.
PILL_RE = re.compile(r"^\s*\+\s*\d+\s*$")
PILL_XPATH = "starts-with(normalize-space(text()), '+')"
TASKS_BUDGET = 25 * 60  # seconds for the whole task loop; each task takes 1-2 min on a Pi
TASK_TRIES = 2

lock = asyncio.Lock()
start_lock = asyncio.Lock()  # serialises login starts (double taps, retries)
login = {}  # chrome, vnc, timer while a login session is open
tasks = set()

# Panel strings; the language follows the browser's Accept-Language.
TEXT = {
    "en": {
        "never_run": "Not run yet", "running": "Checking in…", "collected": "Coins collected",
        "session_expired": "Login needed", "button_not_found": "Button not found", "error": "Failed",
        "last_success": "Last check-in", "checked_at": "Last run", "never": "never",
        "login_expires": "Login valid until", "unknown": "unknown",
        "extra": "Extra tasks today", "coins": "coins", "tasks_running": "running…", "tasks_error": "failed",
        "tasks": "Coin tasks", "t_done": "Done", "t_failed": "Not done (will retry next run)",
        "t_skipped": "Skipped", "t_new": "New since the last run",
        "s_done": "Done", "s_failed": "Not done", "s_skipped": "Skipped",
        "r_ads": "ad task: never automated", "r_other": "not automated by default",
        "retry": "Retry extra tasks", "force": "Try anyway", "by_hand": "Do tasks myself in the browser",
        "ads_note": "Ad tasks are never done by the add-on (that would be fake ad traffic). "
                    "Open the browser to do them yourself.",
        "no_tasks": "No task list yet. Retry to load it.",
        "f_nocomplete": "Opened it, but AliExpress did not count it (it probably needs the app)",
        "f_api": "AliExpress refused it", "f_timeout": "Could not find or tap it on the coins page (timed out)",
        "f_error": "Error", "f_budget": "Not tried: the 25-minute limit ran out",
        "f_unknown": "No reason recorded",
        "collect": "Check in now", "login": "Open browser to log in",
        "back": "Back to browser", "close": "Close browser",
        "login_open": "The login browser is open. It closes by itself after 15 minutes.",
        "screenshot": "Last screenshot",
        "coupons": "Coupons", "c_url": "Product link", "c_codes": "Coupon codes (paste the whole list)",
        "c_apply": "Apply coupons", "c_running": "Applying coupons…", "c_note":
            "Adds the product to the cart, opens its order page and tries each code there, so accepted "
            "codes are saved on your account. No order is placed.",
        "c_accepted": "Accepted", "c_minimum": "Below minimum", "c_rejected": "Rejected",
        "c_unknown": "Unclear", "c_pending": "Not tried", "c_error": "Coupon run failed",
        "c_more": "{n} codes", "c_last": "Last run",
        "c_terms": "R$ {discount} off from R$ {minimum}",
        "import": "Import login from a computer",
        "i_note": "Already logged in to AliExpress in Chrome on your computer? Bring that login here "
                  "instead of logging in again in the phone browser. Use the extension in the "
                  "repository's extension/ folder, or paste cookies exported as JSON or cookies.txt.",
        "i_paste": "Exported cookies", "i_apply": "Import login",
        "i_ok": "Login imported ({count} cookies) on {at}. Tap Check in now to test it.",
        "i_error": "Import failed",
        "i_ext": "Extension setup code", "i_copy": "Copy",
        "i_code_note": "Paste this code in the extension. If the address part is not how your computer "
                       "reaches Home Assistant, change it (for example to its IP address).",
        "i_port_off": "Direct sending is off. To use it, set a port for 8100/tcp on the add-on's "
                      "Configuration tab, under Network, and restart the add-on.",
        "i_new_token": "Make a new token", "i_paste_manual": "Paste cookies by hand",
        "help": "Log in once with the browser button. Home Assistant then triggers the daily "
                "check-in; see the add-on's Documentation tab.",
    },
    "pt": {
        "never_run": "Ainda não rodou", "running": "Fazendo check-in…", "collected": "Moedas coletadas",
        "session_expired": "Precisa fazer login", "button_not_found": "Botão não encontrado",
        "error": "Falhou",
        "last_success": "Último check-in", "checked_at": "Última execução", "never": "nunca",
        "login_expires": "Login válido até", "unknown": "desconhecido",
        "extra": "Tarefas extras hoje", "coins": "moedas", "tasks_running": "em andamento…",
        "tasks_error": "falhou",
        "tasks": "Tarefas de moedas", "t_done": "Feitas", "t_failed": "Não feitas (tenta de novo na próxima)",
        "t_skipped": "Ignoradas", "t_new": "Novas desde a última execução",
        "s_done": "Feita", "s_failed": "Não feita", "s_skipped": "Ignorada",
        "r_ads": "anúncio: nunca automatizada", "r_other": "não automatizada por padrão",
        "retry": "Tentar tarefas extras de novo", "force": "Tentar mesmo assim",
        "by_hand": "Fazer as tarefas eu mesmo no navegador",
        "ads_note": "Tarefas com anúncio nunca são feitas pelo add-on (seria tráfego falso de anúncio). "
                    "Abra o navegador para fazê-las você mesmo.",
        "no_tasks": "Ainda não há lista de tarefas. Tente de novo para carregá-la.",
        "f_nocomplete": "Abriu, mas o AliExpress não contou (provavelmente precisa do app)",
        "f_api": "O AliExpress recusou", "f_timeout": "Não achou ou não conseguiu tocar na tarefa (tempo esgotado)",
        "f_error": "Erro", "f_budget": "Não tentada: acabou o limite de 25 minutos",
        "f_unknown": "Sem motivo registrado",
        "collect": "Fazer check-in agora", "login": "Abrir navegador para login",
        "back": "Voltar ao navegador", "close": "Fechar navegador",
        "login_open": "O navegador de login está aberto. Ele fecha sozinho após 15 minutos.",
        "screenshot": "Última captura de tela",
        "coupons": "Cupons", "c_url": "Link do produto", "c_codes": "Códigos de cupom (cole a lista inteira)",
        "c_apply": "Aplicar cupons", "c_running": "Aplicando cupons…", "c_note":
            "Adiciona o produto ao carrinho, abre a página do pedido e testa cada código ali, para os "
            "códigos aceitos ficarem salvos na conta. Nenhum pedido é feito.",
        "c_accepted": "Aceito", "c_minimum": "Abaixo do mínimo", "c_rejected": "Recusado",
        "c_unknown": "Incerto", "c_pending": "Não testado", "c_error": "Falha ao aplicar cupons",
        "c_more": "{n} códigos", "c_last": "Última execução",
        "c_terms": "R$ {discount} de desconto a partir de R$ {minimum}",
        "import": "Importar login do computador",
        "i_note": "Já está logado no AliExpress no Chrome do computador? Traga esse login para cá em "
                  "vez de logar de novo no navegador de celular. Use a extensão da pasta extension/ do "
                  "repositório, ou cole cookies exportados em JSON ou cookies.txt.",
        "i_paste": "Cookies exportados", "i_apply": "Importar login",
        "i_ok": "Login importado ({count} cookies) em {at}. Toque em Fazer check-in agora para testar.",
        "i_error": "Falha ao importar",
        "i_ext": "Código de configuração da extensão", "i_copy": "Copiar",
        "i_code_note": "Cole este código na extensão. Se o endereço no começo não for o que seu computador "
                       "usa para acessar o Home Assistant, troque (por exemplo, pelo IP dele).",
        "i_port_off": "O envio direto está desligado. Para usar, defina uma porta para 8100/tcp na aba "
                      "Configuração do add-on, em Rede, e reinicie o add-on.",
        "i_new_token": "Gerar novo token", "i_paste_manual": "Colar cookies manualmente",
        "help": "Faça login uma vez pelo botão do navegador. O Home Assistant dispara o check-in "
                "diário; veja a aba Documentação do add-on.",
    },
}
# Status icon per tone, drawn in the hero's round badge.
_SVG = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{}</svg>')
ICONS = {
    "ok": _SVG.format('<path d="M5 12.5l4.5 4.5L19 7.5"/>'),
    "busy": _SVG.format('<path d="M12 3a9 9 0 1 0 9 9"/>'),
    "warn": _SVG.format('<path d="M12 7v6M12 17v.1"/>'),
    "bad": _SVG.format('<path d="M7 7l10 10M17 7L7 17"/>'),
    "idle": _SVG.format('<circle cx="12" cy="12" r="8"/><path d="M12 8v4l2.5 2.5"/>'),
}
TONE = {"collected": "ok", "running": "busy", "session_expired": "warn", "button_not_found": "warn",
        "error": "bad", "never_run": "idle"}


def now():
    return datetime.datetime.now().astimezone()


def reason_text(reason, t):
    """A failed task's reason ({"code", "detail"}) in the panel's language."""
    reason = reason or {}
    text = t.get(f"f_{reason.get('code')}", t["f_unknown"])
    return f"{text}: {reason['detail']}" if reason.get("detail") else text


def load_status():
    try:
        with open(STATUS_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {"status": "never_run", "detail": "", "checked_at": None, "last_success": None}


def login_expires():
    """When the login cookies expire (ISO 8601), or None if there are none.

    AliExpress can still end the session earlier on its side; that shows up
    as session_expired on the next check-in.
    """
    try:
        with tempfile.NamedTemporaryFile() as tmp:
            shutil.copyfile(COOKIES, tmp.name)  # Chromium may hold the DB open
            with closing(sqlite3.connect(tmp.name)) as db:
                (us,) = db.execute(
                    "SELECT min(expires_utc) FROM cookies WHERE host_key = '.aliexpress.com'"
                    " AND is_persistent AND name IN (?, ?)", LOGIN_COOKIES).fetchone()
    except (OSError, sqlite3.Error):
        return None
    if not us:
        return None
    epoch = datetime.datetime(1601, 1, 1, tzinfo=datetime.timezone.utc)  # Chromium's cookie epoch
    return (epoch + datetime.timedelta(microseconds=us)).astimezone().isoformat(timespec="seconds")


async def push_state(st):
    attrs = {
        "friendly_name": "AliExpress coins",
        "icon": "mdi:hand-coin",
        "last_success": st.get("last_success"),
        "detail": st.get("detail"),
        "checked_at": st.get("checked_at"),
        "login_expires": login_expires(),
    }
    if EXTRA_TASKS:
        tk = st.get("tasks") or {}
        attrs.update(
            tasks_status=tk.get("status"),
            extra_coins=tk.get("coins", 0) if tk.get("date") == now().date().isoformat() else 0,
            tasks_done=tk.get("done", []),
            tasks_skipped=tk.get("skipped", {}),
            tasks_failed={i["title"]: reason_text(i.get("reason"), TEXT["en"])
                          for i in tk.get("items") or [] if i["state"] == "failed"},
            new_tasks=tk.get("new", []),
            tasks_checked_at=tk.get("checked_at"),
        )
    cp = st.get("coupons")
    if cp:
        attrs.update(
            coupons_status=cp.get("status"),
            coupons_accepted=[i["code"] for i in cp.get("items") or [] if i["state"] == "accepted"],
            coupons_results={i["code"]: f'{i["state"]}: {i.get("msg") or ""}'.rstrip(": ")
                             for i in cp.get("items") or []},
            coupons_checked_at=cp.get("checked_at"),
        )
    try:
        async with ClientSession() as s, s.post(
            f"http://supervisor/core/api/states/{SENSOR}",
            headers={"Authorization": f"Bearer {os.environ['SUPERVISOR_TOKEN']}"},
            json={"state": st["status"], "attributes": attrs},
        ) as r:  # released on exit; an unread reply left "Unclosed connection" in the log
            if r.status >= 400:
                print("push_state failed: HTTP", r.status)
    except Exception as e:  # HA may be restarting; the keepalive loop retries
        print("push_state failed:", e)


async def save_status(status, detail):
    st = load_status()
    st.update(status=status, detail=detail, checked_at=now().isoformat(timespec="seconds"))
    if status == "collected":
        st["last_success"] = now().date().isoformat()
    with open(STATUS_FILE, "w") as f:
        json.dump(st, f)
    await push_state(st)
    return st


async def save_tasks(key="tasks", **fields):
    st = load_status()
    st[key] = {**(st.get(key) or {}), **fields}
    with open(STATUS_FILE, "w") as f:
        json.dump(st, f)
    await push_state(st)


def clear_profile_locks():
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        path = f"{PROFILE}/{name}"
        if os.path.lexists(path):
            os.remove(path)


async def launch(pw, mobile=True):
    clear_profile_locks()
    # Phone emulation: desktop Chromium is redirected to coin-pc-index, which
    # has no check-in ("earn coins on app" QR only). The coupon run is the other
    # way round: the mobile product page hides "Buy now" behind an app banner.
    dev = dict(pw.devices["Pixel 7"]) if mobile else {"viewport": {"width": 1280, "height": 900}}
    dev.pop("default_browser_type", None)
    return await pw.chromium.launch_persistent_context(
        PROFILE,
        executable_path=CHROME,
        headless=False,
        locale=LOCALE,
        timezone_id=TIMEZONE,
        args=CHROME_ARGS,
        env={**os.environ, "DISPLAY": DISPLAY},
        **dev,
    )


async def stop_login():
    if not login:
        return
    if (t := login.get("timer")) and t is not asyncio.current_task():
        t.cancel()
    try:
        login["chrome"].terminate()
        await asyncio.to_thread(login["chrome"].wait, 15)
    finally:
        # Wait for x11vnc to let go of port 5900, or the next login's x11vnc can't bind it.
        login["vnc"].terminate()
        try:
            await asyncio.to_thread(login["vnc"].wait, 5)
        except subprocess.TimeoutExpired:
            login["vnc"].kill()
            await asyncio.to_thread(login["vnc"].wait)
        login.clear()
        lock.release()


async def login_timeout():
    await asyncio.sleep(LOGIN_TIMEOUT)
    await stop_login()


def is_login_wall(page, mtop):
    # The coins API answers FAIL_SYS_SESSION_EXPIRED when logged out.
    # Desktop Chromium is redirected to www.aliexpress.com/p/ug-login-page/ instead.
    return "login.aliexpress" in page.url or "login-page" in page.url or any(
        "coin" in c["api"] and "SESSION_EXPIRED" in (c["body"] or "") for c in mtop)


async def page_text(page):
    """The page's text, or None when the renderer is too busy to answer within a minute."""
    try:
        return await page.inner_text("body", timeout=60000)
    except PlaywrightError:
        return None


def task_title(m):
    return " ".join(m.get("mainTitle", "").split())


def task_done(m):
    return m.get("instanceStatus") == 2 or m.get("timesJoined", 0) >= m.get("timesLimit", 1)


def skip_reason(m):
    """Why a coin task is left alone, or None if the add-on may do it."""
    text = " ".join(str(m.get(k) or "") for k in ("mainTitle", "secondTitle", "materialUrl", "behaviorConfig"))
    if AD_RE.search(text):
        return "ads"
    if m.get("type") not in SAFE_TASK_TYPES:
        return f"type {m.get('type')}: game, order or app-only"
    if m.get("type") == 0 and not m.get("materialUrl"):
        return "no page to open"
    return None


def load_seen():
    try:
        with open(SEEN_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


async def load_task_list(page, run):
    """Reload the coins page and return its coin tasks (None if the list never arrives)."""
    for _ in range(2):  # the Pi sometimes needs more than 90 s for this page
        run["tasks"] = None
        try:
            await page.goto(COIN_URL, wait_until="domcontentloaded", timeout=90000)
        except PlaywrightError:
            continue
        for _ in range(60):
            if run["tasks"] is not None:
                return [m for g in run["tasks"] for m in g.get("materials", [])]
            await page.wait_for_timeout(1000)
    return None


async def do_task(ctx, page, m):
    """Tap a task in the list and stay on the page it opens for as long as it asks."""
    loc = page.get_by_text(task_title(m))  # substring: exact matching misses some titles
    # The page keeps hidden copies of task titles (e.g. inside the closed drawer); the
    # first match can be one of them, and clicking it fails with "Element is not visible".
    shown = loc.filter(visible=True)
    try:
        await shown.first.wait_for(timeout=45000)
    except PlaywrightError:
        # Only a few unfinished tasks are listed; the rest are in the drawer behind "Earn more >".
        await page.get_by_text(EARN_MORE_RE).filter(visible=True).first.click(force=True, timeout=10000)
        try:
            await shown.first.wait_for(timeout=20000)
        except PlaywrightError:
            pass
    try:
        await shown.first.scroll_into_view_if_needed(timeout=20000)
        # Each task row ends in a "+5" pill: that is what starts the task, not the title.
        row = shown.first.locator(f"xpath=ancestor::*[.//*[{PILL_XPATH}]][1]")
        pill = row.get_by_text(PILL_RE).filter(visible=True)
        target = shown
        # Only a pill on the title's own line: a row without one would otherwise find
        # the pill of another task further up the list.
        if await pill.count() == 1:
            tb, pb = await shown.first.bounding_box(), await pill.first.bounding_box()
            if tb and pb and abs((tb["y"] + tb["height"] / 2) - (pb["y"] + pb["height"] / 2)) \
                    < max(tb["height"], pb["height"]):
                target = pill
        await target.first.click(force=True, timeout=15000)
    except PlaywrightError:
        # Last resort: the tap handler sits on the task's row, which a JS click still reaches.
        await loc.first.dispatch_event("click", timeout=10000)
    try:
        secs = int(json.loads(m.get("behaviorConfig") or "{}").get("time") or 15)
    except (ValueError, TypeError, AttributeError):
        secs = 15
    await page.wait_for_timeout(4000)
    target = ctx.pages[-1]  # some tasks open a new tab
    for _ in range((secs + 12) // 3):  # browse: scroll a little every 3 s
        try:
            await target.evaluate("window.scrollBy(0, 350)")
        except PlaywrightError:
            pass
        await page.wait_for_timeout(3000)
    for p in ctx.pages[1:]:
        await p.close()


def fail_reason(e):
    """Why tapping a task raised, as a reason the panel and sensor can show."""
    if type(e).__name__ == "TimeoutError":
        return {"code": "timeout"}
    name = type(e).__name__
    msg = (str(e).splitlines() or [""])[0].removeprefix(f"{name}: ")  # Playwright repeats the name
    return {"code": "error", "detail": f"{name}: {msg}"[:200]}


def allowed(m, force):
    """Whether this run may do the task: safe ones always, forced ones unless they are ads."""
    why = skip_reason(m)
    return why is None or (why != "ads" and str(m.get("taskId")) in force)


async def do_tasks(ctx, page, run, force=frozenset()):
    """Do every allowed coin task until none is left; each one done can unlock another."""
    seen = load_seen()
    first_run = seen is None
    seen = seen or {}
    tries = collections.Counter()
    deadline = time.monotonic() + TASKS_BUDGET
    tasks, new, failures, reasons = [], {}, [], {}
    earned_before = sum(run["earned"])
    while time.monotonic() < deadline:
        tasks = await load_task_list(page, run)
        if tasks is None:
            failures.append("The task list did not load")
            break
        for m in tasks:
            tid = str(m.get("taskId"))
            if tid not in seen:
                seen[tid] = task_title(m)
                if not first_run:
                    new[task_title(m)] = skip_reason(m) or "done automatically"
        todo = [m for m in tasks if not task_done(m) and allowed(m, force)
                and tries[m.get("taskId")] < TASK_TRIES]
        if not todo:
            break
        m = todo[0]
        tries[m.get("taskId")] += 1
        n = len(run["completes"])
        try:
            await do_task(ctx, page, m)
        except PlaywrightError as e:
            failures.append(f"{task_title(m)}: {type(e).__name__}")
            reasons[str(m.get("taskId"))] = fail_reason(e)
            continue
        # The last try decides the reason; a success is confirmed by the next list reload.
        got = run["completes"][n:]
        if any(c["ok"] for c in got):
            reasons.pop(str(m.get("taskId")), None)
        elif got:
            reasons[str(m.get("taskId"))] = {"code": "api", "detail": got[-1]["msg"][:200]}
        else:
            reasons[str(m.get("taskId"))] = {"code": "nocomplete"}
    out_of_time = time.monotonic() >= deadline
    with open(SEEN_FILE, "w") as f:
        json.dump(seen, f, ensure_ascii=False)
    tasks = tasks or []
    run["log"] = failures
    items = [{"id": str(m.get("taskId")), "title": task_title(m), "why": skip_reason(m),
              "state": "done" if task_done(m) else "failed" if allowed(m, force) else "skipped"}
             for m in tasks]
    for i in items:
        if i["state"] == "failed":
            i["reason"] = reasons.get(i["id"]) or {"code": "budget" if out_of_time else "unknown"}
    return {
        "done": [i["title"] for i in items if i["state"] == "done"],
        "skipped": {i["title"]: i["why"] for i in items if i["state"] == "skipped"},
        "failed": [i["title"] for i in items if i["state"] == "failed"],
        "items": items,
        "new": [f"{t} ({why})" for t, why in new.items()],
        "earned": sum(run["earned"]) - earned_before,
    }


async def run_tasks(ctx, page, run, force=frozenset()):
    today = now().date().isoformat()
    st = load_status().get("tasks") or {}
    coins = st.get("coins", 0) if st.get("date") == today else 0
    await save_tasks(status="running", date=today, coins=coins)
    try:
        r = await do_tasks(ctx, page, run, force)
    except Exception as e:  # never let the extras turn a good check-in into an error
        await save_tasks(status="error", detail=f"{type(e).__name__}: {e}"[:500],
                         checked_at=now().isoformat(timespec="seconds"))
        return
    await save_tasks(status="finished", detail="; ".join(run["log"])[:500], coins=coins + r["earned"],
                     done=r["done"], skipped=r["skipped"], failed=r["failed"], items=r["items"],
                     new=r["new"], checked_at=now().isoformat(timespec="seconds"))


async def collect(tasks_only=False, force=frozenset()):
    """Check in (or, with tasks_only, skip straight to the coin tasks).

    Returns (status, detail) for the check-in, or None when tasks_only ran the tasks.
    """
    mtop = []
    run = {"tasks": None, "earned": [], "log": [], "completes": []}

    async def on_response(r):
        if "acs.aliexpress.com/h5/mtop" not in r.url:
            return
        try:
            body = await r.text()
        except Exception:
            body = None
        api = r.url.split("/h5/")[1].split("/")[0]
        try:
            if body and "task.delivery.query" in api:
                run["tasks"] = json.loads(body)["data"]["result"]
            elif body and "task.process.complete" in api:
                j = json.loads(body)
                res = (j.get("data") or {}).get("result") or {}
                ok = bool(res.get("completeSuccess"))
                # mtop puts its outcome in "ret", e.g. ["FAIL_BIZ_TASK_EXPIRED::..."]
                run["completes"].append({"ok": ok, "msg": str(res.get("errorMsg") or res.get("errorCode")
                                                              or "; ".join(j.get("ret") or []))})
                if ok:
                    run["earned"].append(sum(int(i.get("interestNum") or 0)
                                             for i in (res.get("interestIssueResultMap") or {}).values()))
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
        if "stay.time.report" not in api:  # a heartbeat every few seconds while browsing
            mtop.append({"api": api, "status": r.status, "body": body and body[:3000]})

    async with async_playwright() as pw:
        ctx = await launch(pw)
        page, clicked = None, None
        try:
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            ctx.on("response", on_response)  # the context: some tasks open new tabs
            # The page keeps loading ads and polling, so "load" can take minutes and
            # networkidle never comes: wait for the DOM, then for the check-in itself.
            for attempt in range(2):  # the Pi sometimes needs more than 90 s for this page
                try:
                    await page.goto(COIN_URL, wait_until="domcontentloaded", timeout=90000)
                except PlaywrightError:
                    if attempt:
                        raise
                    continue
                break
            # While the page builds itself, a Pi short on memory can leave the renderer
            # unresponsive for 30 s and more, and a tap then times out. Wait until the
            # button is there and the page answers quickly again.
            before, deadline = "", time.monotonic() + 240
            while time.monotonic() < deadline:
                t = time.monotonic()
                text = await page_text(page)
                settled = text is not None and time.monotonic() - t < 2
                before = text or before
                if DONE_RE.search(before) or is_login_wall(page, mtop):
                    break
                if settled and await page.get_by_text(BUTTON_RE).count():
                    break
                await page.wait_for_timeout(2000)
            if is_login_wall(page, mtop):
                result = ("session_expired", "The coins page asked for a login")
            elif tasks_only:
                result = None
            elif DONE_RE.search(before):
                result = ("collected", "The coins page shows today's check-in as done")
            else:
                n_before = len(mtop)
                for loc in (page.get_by_role("button", name=BUTTON_RE), page.get_by_text(BUTTON_RE)):
                    if await loc.count():
                        clicked = (await loc.first.inner_text(timeout=30000)).strip()
                        # force: the "Collect" button pulses (CSS scale animation), so
                        # Playwright's wait-for-stable check never passes.
                        try:
                            await loc.first.click(timeout=30000, force=True)
                        except PlaywrightError:
                            # If the tap still stalls, a JS click reaches the same handler.
                            await loc.first.dispatch_event("click", timeout=30000)
                        await page.wait_for_timeout(8000)
                        break
                after = await page_text(page) or ""
                # Only the sign API counts; stay.time.report also answers SUCCESS every few seconds.
                signed = [c for c in mtop[n_before:] if "sign.execute" in c["api"]
                          and '"issuePrizeSuccess":true' in (c["body"] or "")]
                if clicked and (signed or DONE_RE.search(after)):
                    result = ("collected", f"Clicked '{clicked}'")
                elif clicked:
                    result = ("error", f"Clicked '{clicked}' but got no confirmation")
                else:
                    result = ("button_not_found", "No check-in button on the coins page")
            if result is None:
                await run_tasks(ctx, page, run, force)
            elif EXTRA_TASKS and result[0] == "collected":
                await save_status(*result)  # report the check-in now; the tasks take minutes
                await run_tasks(ctx, page, run)
        finally:
            # Saved on failures too: they are the runs that need debugging.
            if page:
                try:
                    await page.screenshot(path=SHOT_FILE)
                    text = (await page.inner_text("body"))[:5000]
                except Exception as e:
                    text = f"(page unreadable: {e})"
                with open(RUN_FILE, "w") as f:
                    json.dump({"when": now().isoformat(), "url": page.url, "clicked": clicked,
                               "text": text, "task_log": run["log"], "mtop": mtop},
                              f, ensure_ascii=False, indent=1)
            await ctx.close()
    return result


async def run_collect(tasks_only=False, force=frozenset()):
    if lock.locked() and login:
        await stop_login()
    async with lock:
        if tasks_only:
            await save_tasks(status="running")  # the check-in state stays as it is
        else:
            await save_status("running", "")
        try:
            result = await collect(tasks_only, force)
        except Exception as e:
            result = "error", f"{type(e).__name__}: {e}"[:1000]
        if result is None:
            return
        if tasks_only:  # the tasks never started: say why there, not in the check-in state
            await save_tasks(status="error", detail=result[1][:500],
                             checked_at=now().isoformat(timespec="seconds"))
            if result[0] != "session_expired":
                return
        await save_status(*result)


def start_collect(tasks_only=False, force=frozenset()):
    """Start a check-in (or a tasks-only run) in the background; False if a run is going."""
    if lock.locked() and not login:
        return False
    task = asyncio.create_task(run_collect(tasks_only, force))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return True


async def apply_coupons(url, codes):
    """Run coupons.run in the shared browser profile; results land in status["coupons"]."""
    mtop = []

    async def on_response(r):
        if "acs.aliexpress.com/h5/mtop" not in r.url:
            return
        api = r.url.split("/h5/")[1].split("/")[0]
        if "stay.time.report" in api:
            return
        try:
            body = await r.text()
        except Exception:
            body = None
        mtop.append({"api": api, "status": r.status, "body": body and body[:3000]})

    async def progress(items):
        await save_tasks("coupons", items=items)

    async with async_playwright() as pw:
        ctx = await launch(pw, mobile=False)
        page = None
        try:
            page = ctx.pages[0] if ctx.pages else await ctx.new_page()
            ctx.on("response", on_response)
            return await coupons.run(ctx, page, url, codes, mtop, progress)
        finally:
            if page:
                try:
                    await page.screenshot(path=SHOT_FILE)
                    text = (await page.inner_text("body"))[:5000]
                except Exception as e:
                    text = f"(page unreadable: {e})"
                with open(COUPON_RUN_FILE, "w") as f:
                    json.dump({"when": now().isoformat(), "url": page.url, "text": text, "mtop": mtop},
                              f, ensure_ascii=False, indent=1)
            await ctx.close()


async def run_coupons(url, text):
    if lock.locked() and login:
        await stop_login()
    async with lock:
        codes = coupons.parse_codes(text)
        await save_tasks("coupons", status="running", url=url, text=text, detail="",
                         items=[{**c, "state": "pending", "msg": ""} for c in codes])
        try:
            status, detail, items = await apply_coupons(url, codes)
        except Exception as e:
            status, detail, items = "error", f"{type(e).__name__}: {e}"[:500], None
        fields = {"status": status, "detail": detail, "checked_at": now().isoformat(timespec="seconds")}
        if items is not None:
            fields["items"] = items
        await save_tasks("coupons", **fields)
        if status == "session_expired":
            await save_status("session_expired", detail)


def start_coupons(url, text):
    """Start a coupon run in the background; False if any run is going or the input is unusable."""
    if (lock.locked() and not login) or not url.startswith("http") or not coupons.parse_codes(text):
        return False
    task = asyncio.create_task(run_coupons(url, text))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return True


async def api_coupons(request):
    form = await request.post()
    url, text = (form.get("url") or "").strip(), form.get("codes") or ""
    if not url.startswith("http") or not coupons.parse_codes(text):
        raise web.HTTPBadRequest(text="Send url=<product link> and codes=<coupon codes>")
    return await started(request, start_coupons(url, text))


async def started(request, ok):
    # Returns at once (HA's shell_command is killed after 60 s); the result
    # lands in the sensor when the run finishes.
    if not ok:
        raise web.HTTPConflict(text="A check-in is already running")
    await asyncio.sleep(0.5)
    if ingress(request):  # the panel's button, not an HA call
        raise web.HTTPFound(f"{ingress(request)}/")
    return web.json_response({"started": True}, status=202)


async def api_collect(request):
    return await started(request, start_collect())


async def api_tasks(request):
    form = await request.post()
    force = frozenset(form.getall("force", []) + request.query.getall("force", []))
    return await started(request, start_collect(tasks_only=True, force=force))


async def stdin_listener():
    # hassio.addon_stdin writes its input JSON-encoded, possibly without a newline.
    loop = asyncio.get_running_loop()
    buf = b""
    while data := await loop.run_in_executor(None, os.read, 0, 65536):
        # {"coupons": ..., "url": ...} arrives as one JSON object, possibly in several reads.
        if buf or data.lstrip().startswith(b"{"):
            buf += data
            try:
                obj = json.loads(buf)
            except ValueError:
                if len(buf) < 1 << 20:
                    continue
                obj = {}
            buf = b""
            if isinstance(obj, str):  # hassio.addon_stdin JSON-encodes a string input
                try:
                    obj = json.loads(obj)
                except ValueError:
                    obj = {}
            if isinstance(obj, dict) and obj.get("coupons"):
                codes = obj["coupons"]
                codes = "\n".join(codes) if isinstance(codes, list) else str(codes)
                ok = start_coupons(str(obj.get("url") or "").strip(), codes)
                print("stdin: coupons" if ok else "stdin: coupons not started (busy, or bad url/codes)")
            continue
        if b"collect" in data.lower():
            print("stdin: collect" if start_collect() else "stdin: a check-in is already running")
        elif b"tasks" in data.lower():
            print("stdin: tasks" if start_collect(tasks_only=True) else "stdin: a check-in is already running")


def import_token(new=False):
    """The token the extension sends; made on first use and kept in /data."""
    if not new:
        try:
            with open(TOKEN_FILE) as f:
                if token := f.read().strip():
                    return token
        except FileNotFoundError:
            pass
    token = secrets.token_urlsafe(24)
    with open(os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(token)
    return token


async def import_port():
    """The host port mapped to IMPORT_PORT, or None when it is not mapped."""
    try:
        async with ClientSession() as s, s.get(
            "http://supervisor/addons/self/info",
            headers={"Authorization": f"Bearer {os.environ['SUPERVISOR_TOKEN']}"},
        ) as r:
            info = (await r.json())["data"]
        return (info.get("network") or {}).get(f"{IMPORT_PORT}/tcp")
    except Exception as e:
        print("import_port:", e)
        return None


async def import_login(text):
    """Replace the profile's AliExpress cookies; returns how many were added.

    Raises login_import.ImportFailed for an unusable export and web.HTTPConflict
    while a check-in or coupon run is going.
    """
    cookies = login_import.parse(text)
    if lock.locked() and login:
        await stop_login()  # the login browser holds the profile; it is replaced anyway
    if lock.locked():
        raise web.HTTPConflict(text="A check-in is running, try again in a minute")
    async with lock:
        async with async_playwright() as pw:
            ctx = await launch(pw)
            try:
                await login_import.apply(ctx, cookies)
            finally:
                await ctx.close()
        await save_tasks("login_import", count=len(cookies), error="",
                         checked_at=now().isoformat(timespec="seconds"))
    print(f"login imported: {len(cookies)} cookies")
    return len(cookies)


async def panel_import(request):
    form = await request.post()
    try:
        await import_login(form.get("cookies") or "")
    except login_import.ImportFailed as e:
        await save_tasks("login_import", error=str(e))
    except PlaywrightError as e:
        await save_tasks("login_import", error=f"{type(e).__name__}: {e}"[:500])
    raise web.HTTPFound(f"{ingress(request)}/")


async def panel_token(request):
    import_token(new=True)
    raise web.HTTPFound(f"{ingress(request)}/")


@web.middleware
async def need_token(request, handler):
    auth = request.headers.get("Authorization", "")
    if not secrets.compare_digest(auth.encode(), f"Bearer {import_token()}".encode()):
        return web.json_response({"error": "Wrong or missing token"}, status=401)
    return await handler(request)


async def ext_ping(request):
    return web.json_response({"ok": True, "login_expires": login_expires()})


async def ext_login(request):
    if request.content_length and request.content_length > login_import.MAX_TEXT:
        return web.json_response({"error": "The export is too large"}, status=413)
    try:
        count = await import_login(await request.text())
    except login_import.ImportFailed as e:
        await save_tasks("login_import", error=str(e))
        return web.json_response({"error": str(e)}, status=400)
    except web.HTTPConflict as e:
        return web.json_response({"error": e.text}, status=409)
    except PlaywrightError as e:
        msg = f"{type(e).__name__}: {e}"[:500]
        await save_tasks("login_import", error=msg)
        return web.json_response({"error": msg}, status=500)
    return web.json_response({"imported": count, "login_expires": login_expires()})


def ingress(request):
    return request.headers.get("X-Ingress-Path", "")


async def login_start(request):
    async with start_lock:
        if not login:
            if lock.locked():
                raise web.HTTPConflict(text="A check-in is running, try again in a minute")
            await lock.acquire()
            try:
                vnc = subprocess.Popen(["x11vnc", "-display", DISPLAY, "-forever", "-shared",
                                        "-nopw", "-localhost", "-rfbport", "5900", "-quiet"])
                # A plain browser, not driven by Playwright: AliExpress's login
                # captcha rejects automation-controlled browsers (error:aaf1he).
                clear_profile_locks()
                chrome = subprocess.Popen([CHROME, f"--user-data-dir={PROFILE}", "--no-sandbox",
                                           *CHROME_ARGS, COIN_URL],
                                          env={**os.environ, "DISPLAY": DISPLAY})
            except Exception:
                lock.release()
                raise
            login.update(chrome=chrome, vnc=vnc, timer=asyncio.create_task(login_timeout()))
            await asyncio.sleep(3)
    path = f"{ingress(request).lstrip('/')}/websockify"
    raise web.HTTPFound(f"{ingress(request)}/novnc/vnc.html?autoconnect=1&resize=scale"
                        f"&reconnect=1&path={path}")


async def login_stop(request):
    await stop_login()
    raise web.HTTPFound(f"{ingress(request)}/")


async def websockify(request):
    ws = web.WebSocketResponse(protocols=("binary",))
    await ws.prepare(request)
    reader, writer = await asyncio.open_connection("127.0.0.1", 5900)

    async def vnc_to_ws():
        while data := await reader.read(65536):
            await ws.send_bytes(data)
        await ws.close()

    pump = asyncio.create_task(vnc_to_ws())
    async for msg in ws:
        if msg.type == WSMsgType.BINARY:
            writer.write(msg.data)
            await writer.drain()
    pump.cancel()
    writer.close()
    return ws


def short_urls(text):
    """Long links in an error message, cut to their host and path."""
    return re.sub(r"https?://([^/\s?#]+)([^\s?#)]*)[^\s)]*", lambda m: m[1] + m[2], text)


def fmt_time(iso):
    try:
        return datetime.datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return None


async def index(request):
    lang = "pt" if request.headers.get("Accept-Language", "").lower().startswith("pt") else "en"
    t = TEXT[lang]
    st = load_status()
    status = st.get("status", "never_run")
    tk = st.get("tasks") or {}
    tasks_running = tk.get("status") == "running"
    cp = st.get("coupons") or {}
    coupons_running = cp.get("status") == "running"
    base = ingress(request)

    def button(path, label, cls="", method="post", hidden=None):
        if method == "get":
            return f'<a class="btn {cls}" href="{base}{path}">{label}</a>'
        fields = "".join(f'<input type="hidden" name="{k}" value="{html.escape(v)}">'
                         for k, v in (hidden or {}).items())
        return (f'<form method="post" action="{base}{path}">{fields}'
                f'<button class="btn {cls}">{label}</button></form>')

    idle = not login and status != "running" and not tasks_running and not coupons_running
    if login:
        actions = (f'<p class="note">{t["login_open"]}</p>'
                   + button("/login/start", t["back"], "primary", "get") + button("/login/stop", t["close"]))
    elif not idle:
        actions = ""
    else:
        actions = button("/api/collect", t["collect"], "primary") + button("/login/start", t["login"])
    shot = ""
    if os.path.exists(SHOT_FILE):
        shot = (f'<details class="shot"><summary>{t["screenshot"]}</summary>'
                f'<img src="{base}/last.png?{html.escape(str(st.get("checked_at")))}" alt=""></details>')
    extra, task_list = "", ""
    if EXTRA_TASKS:
        coins = tk.get("coins", 0) if tk.get("date") == now().date().isoformat() else 0
        extra = f"+{coins} {t['coins']}"
        if tasks_running:
            extra += f" · {t['tasks_running']}"
        elif tk.get("status") == "error":
            extra += f" · {t['tasks_error']}"
        extra = f"<div><dt>{t['extra']}</dt><dd>{html.escape(extra)}</dd></div>"
        items = tk.get("items")
        if items is not None:
            # Not done first, then skipped, then done: what still earns coins on top.
            order = {"failed": 0, "skipped": 1, "done": 2}
            rows = []
            for i in sorted(items, key=lambda i: order.get(i["state"], 0)):
                why = i.get("why")
                if i["state"] == "failed":
                    note = reason_text(i.get("reason"), t)
                else:
                    note = t["r_ads"] if why == "ads" else f'{t["r_other"]} ({why})' if why else ""
                force = (button("/api/tasks", t["force"], "mini", hidden={"force": i["id"]})
                         if idle and i["state"] == "skipped" and why != "ads" else "")
                note = " · ".join(filter(None, [t["s_" + i["state"]], note]))
                rows.append(f'<li><span class="dot {i["state"]}" aria-hidden="true"></span>'
                            f'<span class="title">{html.escape(i["title"])}'
                            f'<small>{html.escape(note)}</small></span>{force}</li>')
            body = f'<ul class="list">{"".join(rows)}</ul>' if rows else f'<p class="note">{t["no_tasks"]}</p>'
            if tk.get("new"):
                body += f'<h3>{t["t_new"]}</h3><ul>{"".join(f"<li>{html.escape(n)}</li>" for n in tk["new"])}</ul>'
        else:  # status saved by 0.4.0, before items existed
            sections = [(t["t_new"], tk.get("new") or []), (t["t_done"], tk.get("done") or []),
                        (t["t_failed"], tk.get("failed") or []),
                        (t["t_skipped"], [f"{k} ({v})" for k, v in (tk.get("skipped") or {}).items()])]
            body = "".join(f"<h3>{h}</h3><ul>{''.join(f'<li>{html.escape(i)}</li>' for i in items)}</ul>"
                           for h, items in sections if items) or f'<p class="note">{t["no_tasks"]}</p>'
        if tk.get("detail"):
            alert = f'<p class="alert warn">{html.escape(tk["detail"])}</p>'
            body = alert if not items else body + alert
        if any(i.get("why") == "ads" and i["state"] != "done" for i in items or []):
            body += f'<p class="note">{t["ads_note"]}</p>'
        head_actions = ""
        if idle:
            head_actions = (button("/api/tasks", t["retry"], "text")
                            + button("/login/start", t["by_hand"], "text", "get"))
        foot = f'<div class="card-foot">{head_actions}</div>' if head_actions else ""
        task_list = f'<section class="card tasks"><h2>{t["tasks"]}</h2>{body}{foot}</section>'
    def coupon_row(i):
        terms = t["c_terms"].format(**i) if i.get("minimum") else ""
        note = " · ".join(filter(None, [terms, i.get("msg")]))
        return (f'<li><span class="chip c-{i["state"]}">{t["c_" + i["state"]]}</span>'
                f'<span class="title"><code>{html.escape(i["code"])}</code>'
                f'{f"<small>{html.escape(note)}</small>" if note else ""}</span></li>')

    head = f'<p class="alert busy">{t["c_running"]}</p>' if coupons_running else ""
    if cp.get("status") in ("error", "session_expired"):
        head = f'<p class="alert bad"><b>{t["c_error"]}</b>{html.escape(short_urls(cp.get("detail") or ""))}</p>'
    elif cp.get("detail") and not coupons_running:
        head = f'<p class="note">{html.escape(short_urls(cp["detail"]))}</p>'
    form = ""
    if idle:
        form = (f'<form class="coupon-form" method="post" action="{base}/api/coupons">'
                f'<label>{t["c_url"]}<input type="url" name="url" required '
                f'value="{html.escape(cp.get("url") or "")}" placeholder="https://pt.aliexpress.com/item/…"></label>'
                f'<label>{t["c_codes"]}<textarea name="codes" rows="6" required>'
                f'{html.escape(cp.get("text") or "")}</textarea></label>'
                f'<p class="note">{t["c_note"]}</p>'
                f'<button class="btn primary">{t["c_apply"]}</button></form>')
    # Codes that saved something stay in view; the rest fold away once the list is long.
    items = cp.get("items") or []
    keep = [i for i in items if i["state"] in ("accepted", "minimum")] if len(items) > 4 else items
    rest = [i for i in items if i not in keep]
    results = ""
    if keep:
        results += '<ul class="list coupons">' + "".join(map(coupon_row, keep)) + "</ul>"
    if rest:
        counts = collections.Counter(i["state"] for i in rest)
        summary = " · ".join(f'{n} {t["c_" + k].lower()}' for k, n in counts.most_common())
        results += (f'<details class="fold"><summary>{t["c_more"].format(n=len(rest))}'
                    f'<small>{html.escape(summary)}</small></summary>'
                    f'<ul class="list coupons">{"".join(map(coupon_row, rest))}</ul></details>')
    if results:
        results = f'<h3>{t["c_last"]}</h3>{results}'
    coupon_card = (f'<section class="card"><h2>{t["coupons"]}</h2>{head}'
                   f'{form}{results}</section>')
    li = st.get("login_import") or {}
    i_head = ""
    if li.get("error"):
        i_head = f'<p class="note warn-text">{t["i_error"]}: {html.escape(li["error"])}</p>'
    elif li.get("count"):
        i_head = f'<p class="note">{html.escape(t["i_ok"].format(count=li["count"], at=fmt_time(li.get("checked_at")) or ""))}</p>'
    port = await import_port()
    if port:
        host = (request.headers.get("X-Forwarded-Host") or request.host or "homeassistant.local")
        host = re.sub(r":\d+$", "", host.split(",")[0].strip())
        code = html.escape(f"http://{host}:{port}/#{import_token()}")
        ext = (f'<div class="code"><input id="setup-code" readonly value="{code}" onfocus="this.select()">'
               f'<button type="button" class="btn mini" onclick="copyCode(this)">{t["i_copy"]}</button></div>'
               f'<p class="note">{t["i_code_note"]}</p>'
               + button("/login/token", t["i_new_token"], "mini"))
    else:
        ext = f'<p class="note">{t["i_port_off"]}</p>'
    i_form = ""
    if idle:
        i_form = (f'<form class="coupon-form" method="post" action="{base}/login/import">'
                  f'<label>{t["i_paste"]}<textarea name="cookies" rows="4" required '
                  f'placeholder=\'[{{"name": "xman_t", …}}]\'></textarea></label>'
                  f'<button class="btn primary">{t["i_apply"]}</button></form>')
    paste = f'<details class="paste"><summary>{t["i_paste_manual"]}</summary>{i_form}</details>' if i_form else ""
    import_card = (f'<section class="card import"><h2>{t["import"]}</h2>'
                   f'<p class="note">{t["i_note"]}</p>{i_head}'
                   f'<h3>{t["i_ext"]}</h3>{ext}{paste}</section>')
    with open(PANEL, encoding="utf-8") as f:
        template = string.Template(f.read())
    page = template.substitute(
        lang="pt-BR" if lang == "pt" else "en",
        refresh=('<meta http-equiv="refresh" content="5">' if status == "running" else
                 '<meta http-equiv="refresh" content="15">' if tasks_running or coupons_running else ""),
        tone=TONE.get(status, "idle"),
        status=html.escape(t.get(status, status)),
        detail=html.escape(st.get("detail") or ""),
        last_success_label=t["last_success"],
        last_success=html.escape(st.get("last_success") or t["never"]),
        checked_at_label=t["checked_at"],
        checked_at=html.escape(fmt_time(st.get("checked_at")) or t["never"]),
        login_expires_label=t["login_expires"],
        login_expires=html.escape((fmt_time(login_expires()) or "")[:10] or t["unknown"]),
        extra=extra,
        actions=actions,
        icon=ICONS[TONE.get(status, "idle")],
        tasks=task_list + import_card,  # the short cards on the left, coupons (long) on the right
        side=coupon_card,
        shot=shot,
        help=t["help"],
    )
    return web.Response(content_type="text/html", text=page)


async def last_png(request):
    return web.FileResponse(SHOT_FILE)


async def last_coupons(request):
    """The last coupon run's final page text and AliExpress API answers, for debugging."""
    if not os.path.exists(COUPON_RUN_FILE):
        raise web.HTTPNotFound()
    return web.FileResponse(COUPON_RUN_FILE)


async def keepalive():
    # HA forgets API-set states on restart; re-push periodically.
    while True:
        await push_state(load_status())
        await asyncio.sleep(600)


async def on_startup(app):
    os.makedirs(PROFILE, exist_ok=True)
    import_token()
    # The extension's port: a separate app, so only these routes are reachable from the LAN.
    ext = web.Application(middlewares=[need_token], client_max_size=login_import.MAX_TEXT + 1024)
    ext.router.add_get("/ping", ext_ping)
    ext.router.add_post("/api/login", ext_login)
    app["ext"] = web.AppRunner(ext, access_log=None)
    await app["ext"].setup()
    await web.TCPSite(app["ext"], port=IMPORT_PORT).start()
    # Xvfb's stderr is only xkbcomp's warnings about keysyms it doesn't know; report a failed start instead.
    app["xvfb"] = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", f"{W}x{H}x24", "-nolisten", "tcp"],
                                   stderr=subprocess.DEVNULL)
    await asyncio.sleep(1)
    if app["xvfb"].poll() is not None:
        print("Xvfb exited with code", app["xvfb"].returncode)
    app["keepalive"] = asyncio.create_task(keepalive())
    app["stdin"] = asyncio.create_task(stdin_listener())


app = web.Application()
app.on_startup.append(on_startup)
app.router.add_get("/", index)
app.router.add_route("*", "/login/start", login_start)
app.router.add_post("/login/stop", login_stop)
app.router.add_get("/websockify", websockify)
app.router.add_post("/api/collect", api_collect)
app.router.add_post("/api/tasks", api_tasks)
app.router.add_post("/api/coupons", api_coupons)
app.router.add_post("/login/import", panel_import)
app.router.add_post("/login/token", panel_token)
app.router.add_get("/last.png", last_png)
app.router.add_get("/last_coupons.json", last_coupons)
app.router.add_static("/novnc/", "/usr/share/novnc")
web.run_app(app, port=8099)

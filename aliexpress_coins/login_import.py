"""Turn AliExpress cookies exported from a desktop browser into Playwright cookies.

Accepted input:
  - JSON from the add-on's Chrome extension, or from cookie editors that use the
    chrome.cookies shape (a list, or {"cookies": [...]}): name, value, domain, path,
    secure, httpOnly, sameSite, expirationDate, hostOnly, session.
  - Playwright's own shape (expires instead of expirationDate).
  - A Netscape cookies.txt file.

Only cookies for AliExpress domains are kept; everything else in the export is ignored.
"""
import json
import re
import time

DOMAINS = ("aliexpress.com", "aliexpress.us", "aliexpress.ru")
DOMAIN_RE = re.compile(r"(^|\.)aliexpress\.(com|us|ru)$")
# Login ticket cookies; without one of them the export is not a logged-in session.
LOGIN = ("xman_t", "xman_us_t")
SAME_SITE = {"no_restriction": "None", "none": "None", "lax": "Lax", "strict": "Strict"}
MAX_TEXT = 1 << 20


class ImportFailed(ValueError):
    """An export that can't be used; the message is shown to the user."""


def _is_aliexpress(domain):
    return any(domain == d or domain.endswith("." + d) for d in DOMAINS)


def _from_json(data):
    if isinstance(data, dict):
        data = data.get("cookies")
    if not isinstance(data, list):
        raise ImportFailed("Expected a list of cookies")
    return [c for c in data if isinstance(c, dict)]


def _from_netscape(text):
    out = []
    for line in text.splitlines():
        http_only = line.startswith("#HttpOnly_")
        if http_only:
            line = line[len("#HttpOnly_"):]
        elif not line.strip() or line.startswith("#"):
            continue
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) != 7:
            continue
        domain, sub, path, secure, expires, name, value = parts
        exp = int(expires) if expires.strip().lstrip("-").isdigit() else 0
        out.append({"domain": domain, "hostOnly": sub.upper() != "TRUE", "path": path,
                    "secure": secure.upper() == "TRUE", "expirationDate": exp or None,
                    "session": not exp, "name": name, "value": value, "httpOnly": http_only})
    return out


def _convert(c, now):
    name, domain = c.get("name"), str(c.get("domain") or "").strip().lower()
    if not name or not domain:
        return None
    bare = domain.lstrip(".")
    if not _is_aliexpress(bare):
        return None
    host_only = c.get("hostOnly", not domain.startswith("."))
    secure = bool(c.get("secure"))
    same_site = SAME_SITE.get(str(c.get("sameSite") or "").lower(), "Lax")
    if same_site == "None" and not secure:  # Chromium drops SameSite=None without Secure
        same_site = "Lax"
    exp = c.get("expirationDate", c.get("expires"))
    if c.get("session") or exp in (None, -1, 0):
        exp = -1
    else:
        exp = float(exp)
        if exp < now:
            return None  # already expired: adding it would just delete it
    path = str(c.get("path") or "/")
    out = {"name": str(name), "value": str(c.get("value") or ""), "expires": exp,
           "httpOnly": bool(c.get("httpOnly")), "secure": secure, "sameSite": same_site}
    if host_only:  # Playwright makes a host-only cookie only from a url
        out["url"] = f"{'https' if secure else 'http'}://{bare}{path}"
    else:
        out.update(domain="." + bare, path=path)
    return out


def parse(text):
    """The Playwright cookies to add, or ImportFailed with a message for the user."""
    text = (text or "").strip()
    if not text:
        raise ImportFailed("Nothing was pasted")
    if len(text) > MAX_TEXT:
        raise ImportFailed("The export is too large")
    if text[0] in "[{":
        try:
            raw = _from_json(json.loads(text))
        except ValueError as e:
            raise ImportFailed(f"Not valid JSON: {e}") from None
    else:
        raw = _from_netscape(text)
    now = time.time()
    cookies = [c for c in (_convert(c, now) for c in raw) if c]
    if not any(c["name"] in LOGIN for c in cookies):
        raise ImportFailed("No AliExpress login cookie (xman_t) in the export. Log in to "
                           "AliExpress in that browser and export again.")
    return cookies


async def apply(ctx, cookies):
    """Replace the profile's AliExpress cookies with these."""
    await ctx.clear_cookies(domain=DOMAIN_RE)
    await ctx.add_cookies(cookies)

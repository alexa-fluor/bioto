#!/usr/bin/env python
"""
One manual institutional login. The session persists in a Chromium profile that
resolve.py (source 6) reuses headlessly afterwards.

  python scripts/login.py                 opens a visible browser; you log in; press Enter
  python scripts/login.py --check         headless: is the saved session still good?

The profile lives at ~/.config/research-pipeline/browser-profile - OUTSIDE the
project, because it holds session cookies and Codex has shell access to the project.

Configure in keys.env (both optional):
  INSTITUTION_LOGIN_URL      where to start, e.g. your library's remote-access page or
                             an OpenAthens / Shibboleth "institutional login" page
  INSTITUTION_PROXY_PREFIX   EZproxy-style prefix, e.g. https://ezproxy.lib.x.ac.in/login?url=
                             if set, resolve.py routes publisher URLs through it
"""
import argparse, json, os, re, sys
from common import BROWSER_PROFILE, logger, now

log = logger("login")
# Paywalled at most publishers, OA nowhere: a fair test of the session.
TEST_DOIS = ["10.1038/nature14539", "10.1016/j.cell.2021.04.048"]
STATUS = BROWSER_PROFILE.parent / "login.json"


def proxied(url):
    pre = os.getenv("INSTITUTION_PROXY_PREFIX", "")
    return pre + url if pre else url


def try_fetch_pdf(ctx, doi):
    page = ctx.new_page()
    try:
        page.goto(proxied(f"https://doi.org/{doi}"), wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
        m = re.search(r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)',
                      page.content(), re.I)
        if not m:
            return {"doi": doi, "ok": False, "why": "no citation_pdf_url on landing page",
                    "landed": page.url}
        r = ctx.request.get(m.group(1), timeout=60000)
        ok = r.ok and r.body()[:5] == b"%PDF-"
        return {"doi": doi, "ok": ok, "landed": page.url,
                "why": None if ok else f"HTTP {r.status}, not a PDF (paywall or cookie wall)"}
    except Exception as e:
        return {"doi": doi, "ok": False, "why": str(e)[:200]}
    finally:
        page.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="headless session test only")
    ap.add_argument("--start", default=os.getenv("INSTITUTION_LOGIN_URL"),
                    help="URL to open for login")
    a = ap.parse_args()

    from playwright.sync_api import sync_playwright
    BROWSER_PROFILE.mkdir(parents=True, exist_ok=True)
    os.chmod(BROWSER_PROFILE.parent, 0o700)

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(BROWSER_PROFILE), headless=a.check, accept_downloads=True)
        if not a.check:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            start = a.start or proxied(f"https://doi.org/{TEST_DOIS[0]}")
            page.goto(start)
            print("\n  A browser window is open. Log in through your institution there.\n"
                  "  Tip: on a publisher page, use 'Access through your institution'.\n"
                  "  When you can open a paywalled PDF in that window, come back here.\n")
            input("  Press Enter once you're logged in... ")

        results = [try_fetch_pdf(ctx, d) for d in TEST_DOIS]
        ctx.close()

    status = {"checked_at": now(), "ok": any(r["ok"] for r in results), "tests": results}
    STATUS.write_text(json.dumps(status, indent=2))
    print(json.dumps(status, indent=2))
    if not status["ok"]:
        log("session could not fetch a paywalled PDF. Resolution will stop at Unpaywall; "
            "papers it can't find become non-load-bearing. Re-run without --check to log in.")
        sys.exit(1)


if __name__ == "__main__":
    main()

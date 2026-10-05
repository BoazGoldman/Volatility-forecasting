"""Logs into a course site, checks whether a spot opened up, and pings you.

Notifies only when a course flips from full -> available (not on every check),
so you get one message per opening instead of a message every two minutes.
"""
import argparse
import logging
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv
from playwright.sync_api import Page, TimeoutError as PWTimeout, sync_playwright

HERE = Path(__file__).resolve().parent
log = logging.getLogger("course_watcher")

# Alert yourself if checks keep failing (site changed, login broken, ...).
FAILURE_ALERT_THRESHOLD = 5


# --------------------------------------------------------------------- notify
def notify(text: str) -> None:
    sent = False
    token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if token and chat_id:
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
                timeout=15,
            )
            r.raise_for_status()
            sent = True
        except requests.RequestException as e:
            log.error("Telegram send failed: %s", e)

    phone, key = os.getenv("WHATSAPP_PHONE"), os.getenv("CALLMEBOT_API_KEY")
    if phone and key:
        try:
            r = requests.get(
                "https://api.callmebot.com/whatsapp.php",
                params={"phone": phone, "text": text, "apikey": key},
                timeout=30,
            )
            r.raise_for_status()
            sent = True
        except requests.RequestException as e:
            log.error("WhatsApp send failed: %s", e)

    if not sent:
        log.warning("No notifier succeeded (configured?). Message was: %s", text)


# --------------------------------------------------------------------- checks
@dataclass
class Course:
    name: str
    url: str
    selector: str
    number_regex: str | None = None
    available_if_number_above: float = 0
    available_if_text_contains: str | None = None
    unavailable_if_text_contains: str | None = None


def is_available(text: str, c: Course) -> bool:
    if c.number_regex:
        m = re.search(c.number_regex, text)
        if not m:
            raise ValueError(f"regex {c.number_regex!r} found no number in {text!r}")
        return float(m.group(1)) > c.available_if_number_above
    low = text.lower()
    if c.unavailable_if_text_contains and c.unavailable_if_text_contains.lower() in low:
        return False
    if c.available_if_text_contains:
        return c.available_if_text_contains.lower() in low
    if c.unavailable_if_text_contains:
        return True
    raise ValueError(f"course {c.name!r} has no availability rule configured")


def login(page: Page, cfg: dict) -> None:
    user, pw = os.getenv("SITE_USERNAME"), os.getenv("SITE_PASSWORD")
    if not user or not pw:
        sys.exit("SITE_USERNAME / SITE_PASSWORD missing from .env")
    page.goto(cfg["url"], wait_until="domcontentloaded")
    page.fill(cfg["username_selector"], user)
    page.fill(cfg["password_selector"], pw)
    page.click(cfg["submit_selector"])
    page.wait_for_selector(cfg["success_selector"], timeout=30_000)
    log.info("Logged in")


def read_course(page: Page, c: Course, login_cfg: dict) -> str:
    page.goto(c.url, wait_until="domcontentloaded")
    try:
        page.wait_for_selector(c.selector, timeout=15_000)
    except PWTimeout:
        # Most likely the session expired and we got bounced to the login page.
        log.info("Selector not found for %s -- re-logging in", c.name)
        login(page, login_cfg)
        page.goto(c.url, wait_until="domcontentloaded")
        page.wait_for_selector(c.selector, timeout=15_000)
    return page.inner_text(c.selector).strip()


# ----------------------------------------------------------------------- main
def run(cfg: dict, once: bool, headed: bool) -> None:
    courses = [Course(**c) for c in cfg["courses"]]
    interval = max(30, int(cfg.get("interval_seconds", 120)))
    was_available = {c.name: False for c in courses}
    failures = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed)
        page = browser.new_context().new_page()
        login(page, cfg["login"])

        while True:
            try:
                for c in courses:
                    text = read_course(page, c, cfg["login"])
                    avail = is_available(text, c)
                    log.info("%s: %r -> %s", c.name, text, "OPEN" if avail else "full")
                    if avail and not was_available[c.name]:
                        notify(f"Spot open in {c.name}!\n{text}\n{c.url}")
                    was_available[c.name] = avail
                failures = 0
            except Exception as e:  # keep the loop alive; the site will misbehave sometimes
                failures += 1
                log.exception("Check failed (%d in a row)", failures)
                page.screenshot(path=str(HERE / "last_error.png"), full_page=True)
                if failures == FAILURE_ALERT_THRESHOLD:
                    notify(f"Course watcher: {failures} checks failed in a row. Last error: {e}")

            if once:
                break
            time.sleep(interval * random.uniform(1.0, 1.2))

        browser.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", default=str(HERE / "config.yaml"))
    ap.add_argument("--once", action="store_true", help="check once and exit")
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    ap.add_argument("--test-notify", action="store_true", help="send a test message and exit")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(HERE / ".env")

    if args.test_notify:
        notify("Course watcher test message - notifications work.")
        return

    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    run(cfg, args.once, args.headed)


if __name__ == "__main__":
    main()

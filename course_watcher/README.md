# Course watcher

Logs into a course-registration site, checks whether a spot opened in the courses you
care about, and sends you a Telegram and/or WhatsApp message when one does. You then
sign up yourself.

It alerts only when a course flips from full to open, so you get one message per
opening. If checks fail 5 times in a row (site changed, login broken) it messages you
about that too, and saves a screenshot to `last_error.png`.

## Setup

```bash
cd course_watcher
pip install -r requirements.txt
playwright install chromium
cp .env.example .env               # fill in site login + Telegram/WhatsApp
cp config.example.yaml config.yaml # fill in URLs + CSS selectors
python watcher.py --test-notify    # check you receive a message
python watcher.py --once --headed  # watch one check in a visible browser
python watcher.py                  # run continuously
```

### Finding the selectors

Open the page in Chrome, right-click the element (username box, login button, the
"seats left" text) → **Inspect** → right-click the highlighted HTML → **Copy → Copy
selector**. Paste that into `config.yaml`.

### Telegram
1. Message **@BotFather**, send `/newbot`, copy the token into `TELEGRAM_BOT_TOKEN`.
2. Send your new bot any message, then open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `chat.id` into `TELEGRAM_CHAT_ID`.

### WhatsApp (optional)
Uses the free CallMeBot API — follow
https://www.callmebot.com/blog/free-api-whatsapp-messages/ to get an API key.

## Notes
- Sites that require 2FA/SSO with a phone prompt or a CAPTCHA can't be logged into
  automatically this way.
- Keep `interval_seconds` reasonable (default 2 min) and check the site's terms of use.

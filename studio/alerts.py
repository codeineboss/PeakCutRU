"""Messages to your phone: Discord webhook and/or Telegram bot, whichever is set up in Settings."""
import threading
import time
import logging
import re
import traceback

import httpx

import os

from . import accounts, auth, config, ctx


class _BotLogFilter(logging.Filter):
    """Telegram puts the secret in the address; hide it even with HTTP debug logging on."""
    def filter(self, record):
        record.msg = _hide_bot(record.getMessage())
        record.args = ()
        if record.exc_info:
            record.exc_text = _hide_bot("".join(traceback.format_exception(*record.exc_info)))
        return True


def _hide_bot(value):
    value = re.sub(r"/bot[^/\s\"']+", "/bot<redacted>", str(value))
    return re.sub(r"\b\d{5,}:[A-Za-z0-9_-]{20,}\b", "<redacted>", value)


for _name in ("httpx", "httpcore.connection", "httpcore.connection_pool", "httpcore.http11", "httpcore.http2",
              "httpcore.proxy", "httpcore.http_proxy", "httpcore.socks_proxy"):
    logging.getLogger(_name).addFilter(_BotLogFilter())


def _say(ru, en):
    return ru if config.RUSSIAN_PROFILE else en


def status() -> dict:
    """Delivery information the dashboard may show. No message text, bot address or secret is kept here."""
    settings = accounts.settings()
    saved = accounts._read("alert-delivery.json", {})
    saved = saved if isinstance(saved, dict) else {}
    out = {}
    for channel in ("telegram", "discord"):
        item = saved.get(channel) if isinstance(saved.get(channel), dict) else {}
        out[channel] = {"configured": bool(settings["telegram_token"] and settings["telegram_chat"])
                        if channel == "telegram" else bool(settings["discord_webhook"]),
                        "state": item.get("state", "never"), "at": item.get("at"),
                        "attempts": item.get("attempts", 0), "error": item.get("error", ""),
                        "message_id": item.get("message_id")}
    return out


def _remember(channel, result):
    with accounts._lock:
        saved = accounts._read("alert-delivery.json", {})
        saved = saved if isinstance(saved, dict) else {}
        saved[channel] = {**result, "at": time.time()}
        accounts._write("alert-delivery.json", saved)


def _telegram(text, settings) -> dict:
    """Retry only when we know Telegram did not receive the message.

    A timeout while reading or writing, a dropped response and a server error are ambiguous:
    Telegram's sendMessage has no idempotency key. Sending again can duplicate a delivered clip.
    """
    result = {"state": "failed", "attempts": 0, "error": "", "message_id": None}
    for attempt in range(1, 4):
        result["attempts"] = attempt
        try:
            response = httpx.post(f"https://api.telegram.org/bot{settings['telegram_token']}/sendMessage",
                                  json={"chat_id": settings["telegram_chat"], "text": text[:3900]}, timeout=15)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            result["error"] = _say("Telegram: не удалось подключиться; сообщение не отправлено.",
                                   "Telegram: could not connect; the message was not sent.")
            if attempt < 3:
                time.sleep(attempt)
                continue
            break
        except Exception:  # never include an exception or request URL: either can hold the bot token
            result.update(state="unknown", error=_say(
                "Telegram: ответ не получен; доставка не подтверждена. Автоповтор отключён во избежание дубля.",
                "Telegram: delivery is unconfirmed. Not retried because the message may already be delivered."))
            break
        try:
            payload = response.json()
        except (ValueError, TypeError):
            payload = None
        if response.status_code == 200 and isinstance(payload, dict) and payload.get("ok") is True:
            message = payload.get("result") or {}
            message_id = message.get("message_id") if isinstance(message, dict) else None
            result.update(state="sent", error="", message_id=message_id if isinstance(message_id, int) else None)
            break
        code = response.status_code
        if isinstance(payload, dict) and payload.get("ok") is False:
            try:
                code = int(payload.get("error_code") or code)
            except (TypeError, ValueError):
                pass
        if code == 429 and isinstance(payload, dict) and payload.get("ok") is False:
            # Telegram explicitly rejected this attempt; a short Retry-After is safe to honor.
            try:
                parameters = payload.get("parameters")
                delay = float(parameters.get("retry_after", 1)) if isinstance(parameters, dict) else 1
            except (TypeError, ValueError):
                delay = 1
            result["error"] = _say("Telegram: слишком много запросов; сообщение не отправлено.",
                                   "Telegram: rate limited; the message was not sent.")
            if attempt < 3 and 0 <= delay <= 30:
                time.sleep(max(1, delay))
                continue
            break
        if 400 <= response.status_code < 500 or (isinstance(payload, dict) and payload.get("ok") is False
                                                 and 400 <= code < 500):
            result["error"] = _say(f"Telegram отклонил сообщение (код {code}). Проверь токен и Chat ID.",
                                   f"Telegram rejected the message (code {code}). Check the token and Chat ID.")
        else:
            result.update(state="unknown", error=_say(
                f"Telegram: доставка не подтверждена (HTTP {response.status_code}); автоповтора не будет.",
                f"Telegram: delivery unconfirmed (HTTP {response.status_code}); not retried."))
        break
    return result


def send_telegram_test() -> list:
    settings = accounts.settings()
    if not (settings["telegram_token"] and settings["telegram_chat"]):
        raise ValueError(_say("Сначала сохрани токен бота и Chat ID.", "Save a bot token and Chat ID first."))
    result = _telegram(_say("PeakCut: тестовое сообщение. Уведомления работают.",
                            "PeakCut: test message. Alerts are working."), settings)
    _remember("telegram", result)
    return [result["error"]] if result["error"] else []


def configured() -> bool:
    s = accounts.settings()
    return bool(s["discord_webhook"] or (s["telegram_token"] and s["telegram_chat"]))


def send(text: str) -> list:
    """Returns a list of problems (empty when every configured channel accepted the message)."""
    s = accounts.settings()
    problems = []
    if s["discord_webhook"]:
        result = {"state": "sent", "attempts": 1, "error": "", "message_id": None}
        try:
            r = httpx.post(s["discord_webhook"], json={"content": text[:1900], "allowed_mentions": {"parse": []}}, timeout=15)
            if r.status_code >= 400:
                result.update(state="failed", error=f"Discord said {r.status_code}")
        except Exception:  # a webhook address is a secret too
            result.update(state="unknown", error="Discord: delivery unconfirmed")
        _remember("discord", result)
        if result["error"]:
            problems.append(result["error"])
    if s["telegram_token"] and s["telegram_chat"]:
        result = _telegram(text, s)
        _remember("telegram", result)
        if result["error"]:
            problems.append(result["error"])
    return problems


def notify(text: str, kind: str = "live", link: str = ""):
    """Fire and forget, so a slow network never holds up recording or posting. Also shows in the app's bell."""
    try:
        from . import notices
        text, _body, link = notices.localized(kind, text, "", link)
        uid = ctx.uid_or_none()
        if uid:
            notices.add(uid, kind, text[:1].upper() + text[1:160], "", link)
    except Exception:  # noqa: BLE001
        pass
    if configured():
        threading.Thread(target=ctx.bind(_send_background), args=("PeakCut: " + text,), daemon=True).start()


def _send_background(text):
    problems = send(text)
    if problems:
        from . import notices
        notices.add(ctx.uid(), "alert", _say("Доставка уведомления не подтверждена", "Notification delivery needs attention"),
                    " ".join(problems)[:800], "/app/settings")


def digest_loop(make_summary):
    while True:
        time.sleep(60)
        for uid in auth.user_ids():
            try:
                with ctx.as_user(uid):
                    s = accounts.settings()
                    today = time.strftime("%Y-%m-%d")
                    if configured() and time.localtime().tm_hour == s["digest_hour"] and s["last_digest"] != today:
                        accounts.save_settings({"last_digest": today})
                        send(make_summary())
            except Exception:  # noqa: BLE001
                pass


def keep_awake_loop(is_busy):
    """Stops Windows going to sleep while something is recording or waiting to post."""
    if os.name != "nt":
        return  # servers don't go to sleep
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    state = None
    while True:
        want = bool(is_busy())
        if want != state:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if want else 0))
            state = want
        time.sleep(30)


_admin_sent: dict = {}


def admins(key: str, title: str, body: str = "", link: str = "/admin", every: float = 1800):
    """Tell every admin at once, in the bell and by email, at most once per `every` seconds for the same `key`:
    for trouble that stops PeakCut working for everyone (the AI provider refusing calls, for one)."""
    now = time.time()
    if now - _admin_sent.get(key, 0) < every:
        return
    _admin_sent[key] = now

    def run():
        try:
            import sqlalchemy as sa
            from . import config, db, mailer, notices
            with db.engine.connect() as c:
                rows = c.execute(sa.select(db.users.c.id, db.users.c.email).where(
                    db.users.c.is_admin == sa.true(), db.users.c.disabled == sa.false())).all()
            for uid, email in rows:
                notices.add(uid, "alert", title, body, link)
                if email:
                    mailer.send(email, "PeakCut: " + title, title, body, "Open PeakCut", config.PUBLIC_URL + link,
                                "This alert is sent at most once every half hour while the problem lasts.")
        except Exception:  # noqa: BLE001 - an alert must never break the work that raised it
            pass
    threading.Thread(target=run, daemon=True).start()

"""In-app notifications: the bell in the sidebar.

Things worth knowing about without watching the screen: recordings starting, finishing or failing, clips
ready, posts that failed."""
import time
import re

import sqlalchemy as sa

from . import config, ctx, db

KEEP = 100   # newest notifications kept per person
_unread: dict = {}   # user -> (when counted, count)


def localized(kind, title, body="", link=""):
    """Translate known application messages, including old saved notices, without rewriting user content."""
    if not config.RUSSIAN_PROFILE:
        return title, body, link
    if kind == "update" and title in ("PeakCut has been updated", "PeakCut обновлён"):
        return "PeakCut обновлён", "Нажмите, чтобы открыть раздел обновлений.", "/app/settings/updates"
    if kind == "clips":
        match = re.fullmatch(r"(\d+) clips? ready", title, re.I)
        if match:
            title = "Готовых клипов: " + match[1]
        elif title == "Nothing clip-worthy found":
            title = "Подходящих моментов не найдено"
    if kind == "live":
        match = re.fullmatch(r"(.+) went live on (.+), recording started\.", title, re.I)
        if match:
            title = f"{match[1]} в эфире на {match[2]}. Запись началась."
        match = re.fullmatch(r"recording finished for (.+): (\d+) clips, (\d+) min\.", title, re.I)
        if match:
            title = f"Запись {match[1]} завершена. Клипов: {match[2]}, длительность: {match[3]} мин."
        title = re.sub(r"^recording failed for ", "Ошибка записи ", title, flags=re.I)
        title = re.sub(r"^the recording of (.+) was stopped: ", r"Запись \1 остановлена: ", title, flags=re.I)
    if kind == "post":
        title = re.sub(r"^post failed on ", "Не удалось опубликовать в ", title, flags=re.I)
    return title, body, link


def add(uid, kind: str, title: str, body: str = "", link: str = "", ref: str = None, conn=None):
    """Record a notification. With `ref`, the same notification is only ever recorded once."""
    if not uid:
        return
    title, body, link = localized(kind, title, body, link)

    def run(c):
        n = db.notices.c
        if ref and c.execute(sa.select(n.id).where(n.user_id == uid, n.ref == ref)).first():
            return
        c.execute(db.notices.insert().values(user_id=uid, t=time.time(), kind=kind[:20], title=title[:160],
                                             body=(body or "")[:400], link=(link or "")[:200], ref=(ref or None)))
        old = [r[0] for r in c.execute(sa.select(n.id).where(n.user_id == uid).order_by(n.t.desc()).offset(KEEP))]
        if old:
            c.execute(db.notices.delete().where(n.id.in_(old)))
    try:
        if conn is not None:
            return run(conn)
        with db.engine.begin() as c:
            run(c)
    finally:
        _unread.pop(uid, None)
        ctx.bump(uid)


def mine(limit: int = 40) -> dict:
    uid = ctx.uid()
    n = db.notices.c
    with db.engine.connect() as c:
        rows = c.execute(sa.select(db.notices).where(n.user_id == uid).order_by(n.t.desc()).limit(limit)).all()
        unread = c.execute(sa.select(sa.func.count()).select_from(db.notices).where(n.user_id == uid, n.read_at.is_(None))).scalar()
    items = []
    for r in rows:
        title, body, link = localized(r.kind, r.title, r.body, r.link)
        items.append({"id": r.id, "t": r._mapping["t"], "kind": r.kind, "title": title,
                      "body": body, "link": link, "read": bool(r.read_at)})
    return {"unread": int(unread or 0), "items": items}


def unread() -> int:
    uid = ctx.uid()
    got = _unread.get(uid)
    if got and time.time() - got[0] < 20:
        return got[1]
    n = db.notices.c
    with db.engine.connect() as c:
        count = int(c.execute(sa.select(sa.func.count()).select_from(db.notices).where(
            n.user_id == uid, n.read_at.is_(None))).scalar() or 0)
    _unread[uid] = (time.time(), count)
    return count


def read_all():
    n = db.notices.c
    with db.engine.begin() as c:
        c.execute(db.notices.update().where(n.user_id == ctx.uid(), n.read_at.is_(None)).values(read_at=time.time()))
    _unread[ctx.uid()] = (time.time(), 0)

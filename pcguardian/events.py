"""Every event goes to SQLite and (optionally) to every subscribed phone."""

import logging
import time

from . import db, push

log = logging.getLogger(__name__)


def add(kind, title, body="", notify=True):
    from . import tamperlog
    ts = int(time.time())
    tamperlog.append(ts, kind, title, body, 1 if notify else 0)     # sealed into the hash chain (US31)
    log.info("EVENT [%s] %s %s", kind, title, body)
    cp = None
    if kind in tamperlog.ALERT_KINDS:
        try:
            cp = tamperlog.checkpoint("alert")                   # signed right after every security alert
        except Exception:
            log.exception("alert checkpoint failed")
    if notify:
        push.queue_push(title, body, tag=kind, cp=cp)


def recent(limit=100, before_id=None, kind=None):
    sql = "SELECT id, ts, kind, title, body FROM events"
    where, params = [], []
    if before_id:
        where.append("id < ?")
        params.append(before_id)
    if kind:
        where.append("kind = ?")
        params.append(kind)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    return db.query(sql, params)

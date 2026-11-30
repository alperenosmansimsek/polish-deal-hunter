"""Run all subscriptions at fixed times every day (default 08:00, 14:00, 20:00)."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta

from . import config

log = logging.getLogger(__name__)


def next_run(now: datetime, times: list[str]) -> datetime:
    cands = []
    for t in times:
        h, m = (int(x) for x in t.split(":"))
        c = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if c <= now:
            c += timedelta(days=1)
        cands.append(c)
    return min(cands)


def run_forever(job, times: list[str] | None = None, run_now: bool = False):
    times = times or config.RUN_TIMES
    if run_now:
        _safe(job)
    while True:
        nxt = next_run(datetime.now(), times)
        log.info("next run at %s", nxt.strftime("%Y-%m-%d %H:%M"))
        print(f"⏰ Sonraki tarama: {nxt:%Y-%m-%d %H:%M}", flush=True)
        while True:
            left = (nxt - datetime.now()).total_seconds()
            if left <= 0:
                break
            time.sleep(min(left, 60))
        _safe(job)


def _safe(job):
    try:
        job()
    except Exception:
        log.exception("scheduled run failed")

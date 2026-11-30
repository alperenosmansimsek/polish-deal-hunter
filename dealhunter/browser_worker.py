"""Runs the (single-threaded) Playwright browser in its own thread so any worker can request pages."""
from __future__ import annotations

import queue
import threading
from concurrent.futures import Future

from .fetcher import BrowserFetcher, Page


class BrowserWorker:
    def __init__(self, headless: bool | None = None):
        self._q: queue.Queue = queue.Queue()
        self._headless = headless
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def _run(self):
        browser = BrowserFetcher(headless=self._headless)
        try:
            while True:
                job = self._q.get()
                if job is None:
                    break
                url, fut = job
                if fut.set_running_or_notify_cancel():
                    try:
                        fut.set_result(browser.get(url))
                    except Exception as e:  # pragma: no cover
                        fut.set_result(Page(url=url, status=0, html="", mode="browser", error=str(e)[:200]))
        finally:
            browser.close()

    def get(self, url: str, timeout: float = 1800) -> Page:
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="browser", daemon=True)
                self._thread.start()
        fut: Future = Future()
        self._q.put((url, fut))
        try:
            return fut.result(timeout=timeout)
        except Exception as e:
            return Page(url=url, status=0, html="", mode="browser", error=f"browser timeout: {e}"[:200])

    def close(self):
        if self._thread is not None:
            self._q.put(None)
            self._thread.join(timeout=30)
            self._thread = None

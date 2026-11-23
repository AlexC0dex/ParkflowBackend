"""Small per-process login throttler for the MVP API process."""

from dataclasses import dataclass
from threading import Lock
from time import monotonic


@dataclass
class _AttemptWindow:
    started_at: float
    failures: int = 0


class LoginAttemptLimiter:
    """Bound consecutive failures per source within a fixed time window.

    State is process-local; production with multiple API replicas should move
    this counter to a shared store before relying on it as a global limit.
    """

    def __init__(self, *, max_attempts: int = 5, window_seconds: int = 60):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._windows: dict[str, _AttemptWindow] = {}
        self._lock = Lock()

    def _new_window(self, key: str, now: float) -> _AttemptWindow:
        if len(self._windows) >= 10_000:
            expired = [
                candidate
                for candidate, window in self._windows.items()
                if now - window.started_at >= self.window_seconds
            ]
            for candidate in expired:
                self._windows.pop(candidate, None)
            if len(self._windows) >= 10_000:
                oldest = min(self._windows, key=lambda candidate: self._windows[candidate].started_at)
                self._windows.pop(oldest, None)
        window = _AttemptWindow(started_at=now)
        self._windows[key] = window
        return window

    def is_limited(self, key: str) -> bool:
        now = monotonic()
        with self._lock:
            window = self._windows.get(key)
            if window is None or now - window.started_at >= self.window_seconds:
                if window is not None:
                    self._windows.pop(key, None)
                return False
            return window.failures >= self.max_attempts

    def record_failure(self, key: str) -> None:
        now = monotonic()
        with self._lock:
            window = self._windows.get(key)
            if window is None or now - window.started_at >= self.window_seconds:
                window = self._new_window(key, now)
            window.failures += 1

    def record_success(self, key: str) -> None:
        with self._lock:
            self._windows.pop(key, None)

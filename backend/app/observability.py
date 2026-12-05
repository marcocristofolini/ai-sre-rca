from __future__ import annotations

import contextvars
import json
import logging
import math
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Iterable


request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="")
tenant_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("tenant_id", default="")


class JsonLogFormatter(logging.Formatter):
    """Structured JSON log formatter injecting request_id and tenant_id context."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        req_id = request_id_ctx.get()
        if req_id:
            payload["request_id"] = req_id
        tenant_id = tenant_id_ctx.get()
        if tenant_id:
            payload["tenant_id"] = tenant_id
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str = "INFO", json_logs: bool = False) -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not root.handlers:
        handler = logging.StreamHandler()
        root.addHandler(handler)
    if json_logs:
        formatter: logging.Formatter = JsonLogFormatter()
        for handler in root.handlers:
            handler.setFormatter(formatter)


def _escape_label_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _format_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    parts = [f'{k}="{_escape_label_value(v)}"' for k, v in labels]
    return "{" + ",".join(parts) + "}"


class MetricsRegistry:
    """Zero-dependency Prometheus text exposition registry for Tracecroft AI."""

    DEFAULT_BUCKETS: tuple[float, ...] = (
        0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0,
    )

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self._gauges: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self._histograms: dict[str, dict[tuple[tuple[str, str], ...], list[float]]] = defaultdict(dict)
        self._hist_sums: dict[str, dict[tuple[tuple[str, str], ...], float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self._hist_counts: dict[str, dict[tuple[tuple[str, str], ...], int]] = defaultdict(
            lambda: defaultdict(int)
        )
        self._help: dict[str, tuple[str, str]] = {}

    def _register(self, name: str, metric_type: str, help_text: str) -> None:
        if name not in self._help:
            self._help[name] = (metric_type, help_text)

    @staticmethod
    def _key(labels: dict[str, str] | None) -> tuple[tuple[str, str], ...]:
        if not labels:
            return ()
        return tuple(sorted((str(k), str(v)) for k, v in labels.items()))

    def inc(
        self,
        name: str,
        value: float = 1.0,
        labels: dict[str, str] | None = None,
        *,
        help_text: str = "",
    ) -> None:
        key = self._key(labels)
        with self._lock:
            self._register(name, "counter", help_text or f"Counter {name}")
            self._counters[name][key] += value

    def set_gauge(
        self,
        name: str,
        value: float,
        labels: dict[str, str] | None = None,
        *,
        help_text: str = "",
    ) -> None:
        key = self._key(labels)
        with self._lock:
            self._register(name, "gauge", help_text or f"Gauge {name}")
            self._gauges[name][key] = value

    def observe(
        self,
        name: str,
        value: float,
        labels: dict[str, str] | None = None,
        *,
        buckets: Iterable[float] | None = None,
        help_text: str = "",
    ) -> None:
        key = self._key(labels)
        bucket_list = tuple(buckets) if buckets is not None else self.DEFAULT_BUCKETS
        with self._lock:
            self._register(name, "histogram", help_text or f"Histogram {name}")
            if key not in self._histograms[name]:
                self._histograms[name][key] = [0.0] * len(bucket_list)
            counts = self._histograms[name][key]
            for idx, bound in enumerate(bucket_list):
                if value <= bound:
                    counts[idx] += 1.0
            self._hist_sums[name][key] += value
            self._hist_counts[name][key] += 1

    def render(self) -> str:
        lines: list[str] = []
        with self._lock:
            for name in sorted(self._help):
                metric_type, help_text = self._help[name]
                lines.append(f"# HELP {name} {help_text}")
                lines.append(f"# TYPE {name} {metric_type}")
                if metric_type == "counter":
                    for labels, val in sorted(self._counters[name].items()):
                        lines.append(f"{name}{_format_labels(labels)} {val:g}")
                elif metric_type == "gauge":
                    for labels, val in sorted(self._gauges[name].items()):
                        lines.append(f"{name}{_format_labels(labels)} {val:g}")
                elif metric_type == "histogram":
                    for labels, bucket_counts in sorted(self._histograms[name].items()):
                        for bound, count in zip(self.DEFAULT_BUCKETS, bucket_counts, strict=False):
                            b_labels = labels + (("le", f"{bound:g}"),)
                            lines.append(f"{name}_bucket{_format_labels(b_labels)} {count:g}")
                        inf_labels = labels + (("le", "+Inf"),)
                        total = self._hist_counts[name][labels]
                        lines.append(f"{name}_bucket{_format_labels(inf_labels)} {total}")
                        lines.append(f"{name}_sum{_format_labels(labels)} {self._hist_sums[name][labels]:.6f}")
                        lines.append(f"{name}_count{_format_labels(labels)} {total}")
        return "\n".join(lines) + ("\n" if lines else "")


class RateLimiter:
    """In-memory sliding-window rate limiter keyed by scope + caller identity."""

    def __init__(self, window_seconds: float = 60.0) -> None:
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int, *, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        if limit <= 0:
            return True, 0
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, math.ceil(self.window_seconds - (current - bucket[0])))
                return False, retry_after
            bucket.append(current)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any


_SENSITIVE_KEY = re.compile(
    r"(token|password|passwd|secret|authorization|api[-_]?key|access[-_]?key|private[-_]?key|cookie|credential|dsn|connection[-_]?string)",
    re.IGNORECASE,
)

_PEM_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.MULTILINE,
)
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"
)
_BEARER_RE = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE)
_AWS_KEY_RE = re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")
_GITHUB_TOKEN_RE = re.compile(r"\b(gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")
_TRACECROFT_TOKEN_RE = re.compile(r"\b(tc_(?:live|agt|rem)_[A-Za-z0-9_-]{10,}|whsec_[A-Za-z0-9_-]{10,})\b")
_API_KEY_RE = re.compile(r"\b(sk-[A-Za-z0-9_-]{20,}|(?:pk|rk)_(?:live|test)_[A-Za-z0-9]{16,})\b")
_SLACK_WEBHOOK_RE = re.compile(r"https://hooks\.slack\.com/services/[A-Za-z0-9/_-]+")
_URI_CREDS_RE = re.compile(
    r"\b(postgres(?:ql)?|mysql|redis|rediss|amqp|amqps|mongodb(?:\+srv)?|https?)://([^:@\s/]+):([^@\s/]+)@"
)
_INLINE_SECRET_KV_RE = re.compile(
    r"\b(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\s*([=:])\s*([^\s,;\"']{4,})",
    re.IGNORECASE,
)

# PII patterns
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_CPF_RE = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_CARD_CANDIDATE_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")


@dataclass
class RedactionStats:
    total_redactions: int = 0
    categories: dict[str, int] = field(default_factory=dict)

    def record(self, category: str, count: int = 1) -> None:
        if count <= 0:
            return
        self.total_redactions += count
        self.categories[category] = self.categories.get(category, 0) + count


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    if digits[0] not in {"2", "3", "4", "5", "6"}:
        return False
    total = 0
    parity = len(digits) % 2
    for idx, ch in enumerate(digits):
        d = int(ch)
        if idx % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _apply_regex(
    text: str,
    pattern: re.Pattern[str],
    replacement: Any,
    category: str,
    stats: RedactionStats | None,
) -> str:
    updated, count = pattern.subn(replacement, text)
    if count and stats is not None:
        stats.record(category, count)
    return updated


def redact_text(
    text: str,
    *,
    stats: RedactionStats | None = None,
    redact_pii: bool = True,
) -> str:
    """Deterministically scrub credentials, tokens, connection passwords, and optional PII."""
    out = _apply_regex(text, _PEM_PRIVATE_KEY, "[REDACTED_PRIVATE_KEY]", "private_key", stats)
    out = _apply_regex(out, _JWT_RE, "[REDACTED_JWT]", "jwt", stats)
    out = _apply_regex(out, _BEARER_RE, r"\1 [REDACTED_TOKEN]", "auth_header", stats)
    out = _apply_regex(out, _AWS_KEY_RE, "[REDACTED_AWS_KEY]", "aws_key", stats)
    out = _apply_regex(out, _GITHUB_TOKEN_RE, "[REDACTED_GITHUB_TOKEN]", "github_token", stats)
    out = _apply_regex(out, _TRACECROFT_TOKEN_RE, "[REDACTED_TRACECROFT_TOKEN]", "tracecroft_token", stats)
    out = _apply_regex(out, _API_KEY_RE, "[REDACTED_API_KEY]", "api_key", stats)
    out = _apply_regex(out, _SLACK_WEBHOOK_RE, "[REDACTED_SLACK_WEBHOOK]", "slack_webhook", stats)
    out = _apply_regex(out, _URI_CREDS_RE, r"\1://\2:[REDACTED_PASSWORD]@", "uri_password", stats)
    out = _apply_regex(out, _INLINE_SECRET_KV_RE, r"\1\2[REDACTED_SECRET]", "inline_secret", stats)

    if redact_pii:
        out = _apply_regex(out, _EMAIL_RE, "[REDACTED_EMAIL]", "email", stats)
        out = _apply_regex(out, _CPF_RE, "[REDACTED_CPF]", "cpf", stats)
        out = _apply_regex(out, _SSN_RE, "[REDACTED_SSN]", "ssn", stats)

        def _replace_card(match: re.Match[str]) -> str:
            raw = match.group(0)
            digits = re.sub(r"[ -]", "", raw)
            if _luhn_valid(digits):
                if stats is not None:
                    stats.record("payment_card", 1)
                return "[REDACTED_CARD]"
            return raw

        out = _CARD_CANDIDATE_RE.sub(_replace_card, out)

    return out


def redact_for_llm(
    value: Any,
    *,
    depth: int = 0,
    stats: RedactionStats | None = None,
    redact_pii: bool = True,
) -> Any:
    """Recursively bound and redact operational data before any outbound LLM request."""
    if depth >= 4:
        return "[truncated-depth]"
    if isinstance(value, dict):
        output: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 50:
                output["__truncated__"] = True
                break
            key_text = str(key)[:128]
            if _SENSITIVE_KEY.search(key_text):
                if stats is not None:
                    stats.record("sensitive_key", 1)
                output[key_text] = "[REDACTED]"
            else:
                output[key_text] = redact_for_llm(
                    item,
                    depth=depth + 1,
                    stats=stats,
                    redact_pii=redact_pii,
                )
        return output
    if isinstance(value, (list, tuple)):
        items = list(value)
        sanitized = [
            redact_for_llm(item, depth=depth + 1, stats=stats, redact_pii=redact_pii)
            for item in items[:50]
        ]
        if len(items) > 50:
            sanitized.append("[truncated-items]")
        return sanitized
    if isinstance(value, str):
        scrubbed = redact_text(value, stats=stats, redact_pii=redact_pii)
        return scrubbed if len(scrubbed) <= 1000 else scrubbed[:1000] + "…[truncated]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return redact_text(str(value)[:1000], stats=stats, redact_pii=redact_pii)

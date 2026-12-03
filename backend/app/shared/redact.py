"""Redact secrets and personal data before anything is stored or sent to a model provider."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Order matters: more specific patterns first so their matches aren't partially eaten by broader ones.
PATTERNS: list[tuple[str, re.Pattern]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)),
    ("conn_string", re.compile(r"\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s@/]+@[^\s/]+", re.I)),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{12,}")),
    ("api_key", re.compile(r"\b(?:sk|pk|rk|ghp|gho|xox[abp])[-_][A-Za-z0-9_-]{12,}\b")),
    # env-var style names count too (SMTP_PASSWORD, DB_PASS, GITHUB_TOKEN, AWS_SECRET_ACCESS_KEY): "_" is a word character,
    # so a bare \bpassword\b never matches inside them. The name must END at the keyword (plus optional _suffix) and be followed
    # by = or :, so "passenger=12" / "compass: north" are not touched.
    ("secret_assignment", re.compile(
        r"(?i)\b((?:[a-z0-9]+[_.-])*(?:password|passwd|pass|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret)(?:_[a-z0-9]+)?)(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;&]+)")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # not part of an identifier (HDFS "blk_-1608999687919862906", "order-4111..."): ~10% of random digit runs pass Luhn.
    # Ends on a digit so the separator after the number is kept.
    ("credit_card", re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?![\w-])")),
    ("ipv4", re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")),
    ("ipv6", re.compile(r"\b(?:[0-9a-f]{1,4}:){4,7}[0-9a-f]{1,4}\b", re.I)),
]


def _luhn_ok(digits: str) -> bool:
    d = [int(c) for c in digits if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    s = 0
    for i, x in enumerate(reversed(d)):
        if i % 2:
            x *= 2
            x -= 9 if x > 9 else 0
        s += x
    return s % 10 == 0


@dataclass
class RedactionResult:
    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def redacted(self) -> bool:
        return bool(self.counts)


def redact(text: str, kinds: set[str] | None = None) -> RedactionResult:
    counts: dict[str, int] = {}
    out = text
    for kind, rx in PATTERNS:
        if kinds is not None and kind not in kinds:
            continue

        def repl(m: re.Match, kind=kind) -> str:
            if kind == "credit_card" and not _luhn_ok(m.group(0)):
                return m.group(0)
            counts[kind] = counts.get(kind, 0) + 1
            if kind == "secret_assignment":
                return f"{m.group(1)}{m.group(2)}[REDACTED:{kind}]"
            return f"[REDACTED:{kind}]"

        out = rx.sub(repl, out)
    return RedactionResult(out, counts)

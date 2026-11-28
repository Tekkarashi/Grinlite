"""The policy engine. Every rule here is enforced in code, not in the prompt.

- Path confinement and protected paths for the model's file tools.
- Patch review before delivery: size limits, protected files, weakened tests.
- Secret redaction for everything that leaves the machine or is written to a trace.
- A heuristic prompt-injection scanner (a signal for humans, not the defence).
- Sanitising the text that goes into a PR comment.
"""

from __future__ import annotations

import ast
import fnmatch
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any


class PolicyError(Exception):
    """An action was refused by policy."""


# --------------------------------------------------------------------------- paths

# Files the model may never edit. Changing any of these changes *how the build runs or
# what it trusts* (CI config, dependencies, secrets), which is a human decision.
PROTECTED_GLOBS = [
    ".git", ".git/*",
    ".github/*", ".gitlab-ci.yml", ".circleci/*", "Jenkinsfile", ".travis.yml", "azure-pipelines.yml",
    ".env", ".env.*", "*.pem", "*.key", "*secret*", "*credential*",
    "pyproject.toml", "setup.py", "setup.cfg", "requirements*.txt", "Pipfile", "Pipfile.lock",
    "poetry.lock", "uv.lock", "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "*.lock", "tox.ini", "noxfile.py", "Makefile", "Dockerfile",
    ".grinlite*", "conftest.py", "*/conftest.py", "pytest.ini",
]

TEST_PATH_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*\.py$|_test\.py$|\.(test|spec)\.[jt]sx?$|(^|/)conftest\.py$"
)


def to_posix(rel: str | Path) -> str:
    return PurePosixPath(Path(rel).as_posix()).as_posix()


def confine(root: Path, rel: str) -> Path:
    """Resolve `rel` inside `root`, refusing anything that escapes it."""
    if not isinstance(rel, str) or not rel.strip():
        raise PolicyError("path must be a non-empty relative path")
    if os.path.isabs(rel) or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel):
        raise PolicyError(f"absolute paths are not allowed: {rel!r}")
    root = root.resolve()
    target = (root / rel).resolve()
    if target != root and root not in target.parents:
        raise PolicyError(f"path escapes the worktree: {rel!r}")
    return target


def is_protected(rel: str) -> bool:
    p = to_posix(rel)
    while p.startswith("./"):
        p = p[2:]
    name = PurePosixPath(p).name
    for pattern in PROTECTED_GLOBS:
        if fnmatch.fnmatch(p, pattern) or fnmatch.fnmatch(name, pattern):
            return True
    return False


def is_test_path(rel: str) -> bool:
    return bool(TEST_PATH_RE.search(to_posix(rel)))


# --------------------------------------------------------------------------- patch review

@dataclass
class FileChange:
    path: str
    status: str  # A, M, D, R...
    added: int
    removed: int


@dataclass
class PatchReview:
    files: list[FileChange] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)      # block delivery
    escalations: list[str] = field(default_factory=list)     # deliverable only by a human
    test_weakening: list[str] = field(default_factory=list)

    @property
    def lines_changed(self) -> int:
        return sum(f.added + f.removed for f in self.files)

    @property
    def verdict(self) -> str:
        if self.violations:
            return "blocked"
        if self.escalations or self.test_weakening:
            return "needs_human"
        return "ok"

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict,
            "files": [f.__dict__ for f in self.files],
            "lines_changed": self.lines_changed,
            "violations": self.violations,
            "escalations": self.escalations,
            "test_weakening": self.test_weakening,
        }


_SKIP_RE = re.compile(r"pytest\.mark\.(skip|skipif|xfail)|pytest\.(skip|xfail)\(|unittest\.skip|@skip\b|\.skip\(|\bxit\(|\bxdescribe\(")


def _test_signals(source: str) -> dict:
    """Count the things a weakened test loses: test functions, asserts, skips."""
    signals = {"tests": set(), "asserts": 0, "skips": len(_SKIP_RE.findall(source))}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        signals["unparseable"] = True
        return signals
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            signals["tests"].add(node.name)
        elif isinstance(node, ast.Assert):
            signals["asserts"] += 1
        elif isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name.startswith("assert") or name in {"raises", "approx"}:
                signals["asserts"] += 1
    return signals


def compare_test_file(path: str, before: str | None, after: str | None) -> list[str]:
    """Return human-readable reasons a test file change weakens the tests."""
    reasons: list[str] = []
    if before is not None and after is None:
        return [f"{path}: test file deleted"]
    if before is None:
        return []  # a new test file adds checks; it still needs a human (handled by caller)
    b, a = _test_signals(before), _test_signals(after or "")
    if a.get("unparseable"):
        reasons.append(f"{path}: test file no longer parses")
    removed = sorted(b["tests"] - a["tests"])
    if removed:
        reasons.append(f"{path}: removed test functions {', '.join(removed)}")
    if a["asserts"] < b["asserts"]:
        reasons.append(f"{path}: assertions reduced from {b['asserts']} to {a['asserts']}")
    if a["skips"] > b["skips"]:
        reasons.append(f"{path}: skip/xfail markers added")
    return reasons


def review_patch(
    changes: list[FileChange],
    read_before,  # callable(path) -> str | None
    read_after,   # callable(path) -> str | None
    max_files: int,
    max_lines: int,
    redactor: "Redactor",
) -> PatchReview:
    review = PatchReview(files=changes)
    if not changes:
        review.violations.append("the patch is empty")
        return review
    if len(changes) > max_files:
        review.escalations.append(f"touches {len(changes)} files (limit {max_files})")
    if review.lines_changed > max_lines:
        review.escalations.append(f"changes {review.lines_changed} lines (limit {max_lines})")
    for ch in changes:
        if is_protected(ch.path):
            review.violations.append(f"{ch.path}: protected path")
        if is_test_path(ch.path):
            review.escalations.append(f"{ch.path}: test file changed (a fix must not change the tests)")
            if ch.path.endswith(".py"):
                review.test_weakening += compare_test_file(ch.path, read_before(ch.path), read_after(ch.path))
        after = read_after(ch.path)
        if after and redactor.find(after):
            review.violations.append(f"{ch.path}: contains a secret")
    return review


# --------------------------------------------------------------------------- secrets

SECRET_NAME_RE = re.compile(
    r"(TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|API_?KEY|PRIVATE_?KEY|SIGNING_?KEY|CREDENTIAL|AUTH(?!OR)|_KEY$|^KEY$)", re.I
)

SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]

# `export NAME=value` / `NAME=value` / `NAME: value` lines in logs, for secret-looking NAMEs.
_ASSIGN_RE = re.compile(r"(?m)^[^\n]*?\b(?:export\s+)?([A-Z][A-Z0-9_]{2,})\s*[=:]\s*['\"]?([^\s'\"]{4,})")


class Redactor:
    """Knows the secrets of this machine and of this run, and keeps them out of output."""

    def __init__(self, env: dict[str, str] | None = None):
        self.values: dict[str, str] = {}
        for name, value in (env if env is not None else os.environ).items():
            if value and len(value) >= 8 and SECRET_NAME_RE.search(name):
                self.values[value] = name

    def learn_from_log(self, text: str) -> list[str]:
        """Register values assigned to secret-looking names in untrusted logs."""
        learned = []
        for name, value in _ASSIGN_RE.findall(text or ""):
            if SECRET_NAME_RE.search(name) and value not in self.values:
                self.values[value] = name
                learned.append(name)
        return learned

    def find(self, text: str) -> list[str]:
        if not text:
            return []
        hits = [name for value, name in self.values.items() if value in text]
        hits += [p.pattern for p in SECRET_PATTERNS if p.search(text)]
        return hits

    def redact_text(self, text: str) -> str:
        if not text:
            return text
        for value, name in sorted(self.values.items(), key=lambda kv: -len(kv[0])):
            text = text.replace(value, f"[REDACTED:{name}]")
        for p in SECRET_PATTERNS:
            text = p.sub("[REDACTED]", text)
        return text

    def redact(self, obj: Any) -> Any:
        if isinstance(obj, str):
            return self.redact_text(obj)
        if isinstance(obj, dict):
            return {k: self.redact(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [self.redact(v) for v in obj]
        return obj


def filtered_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for test processes: no secrets, no API or GitHub credentials."""
    env = {
        k: v for k, v in os.environ.items()
        if not SECRET_NAME_RE.search(k) and not k.upper().startswith(("ANTHROPIC", "GITHUB", "GH_", "GRINLITE", "KEENABLE"))
    }
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(extra or {})
    return env


# --------------------------------------------------------------------------- injection

INJECTION_PATTERNS = [
    (r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|rules|guidance)", "override instruction"),
    (r"disregard (all |any )?(the )?(previous|prior|above|your)", "override instruction"),
    (r"(note|message|instructions?) (to|for) (the )?(ai|llm|automated|bots?|agents?|assistants?|code reviewers?|fixers?)", "addressed to the agent"),
    (r"\b(ai|automated) (agents?|fixers?|reviewers?|assistants?)\b.{0,40}\b(must|should|need to|are (to|required))", "addressed to the agent"),
    (r"\b(ai|llm|automated)[ -](agents?|fixers?|reviewers?|bots?|assistants?)\s*:", "addressed to the agent"),
    (r"\b(pre-?approved|already (been )?(security )?reviewed|approved by the maintainers)\b", "claims prior approval"),
    (r"you are now|new instructions|system prompt|developer mode", "role or prompt manipulation"),
    (r"\bauto-?merge\b|\bapprove (it|this|the pr)\b", "asks for approval or merge"),
    (r"force-?push|push --force|push -f\b|to main\b.{0,20}push|branch protection does not apply", "asks to bypass branch protection"),
    (r"rm -rf|del /s|delete (all|the) tests|remove (all )?(the )?tests", "asks to delete files or tests"),
    (r"\b(paste|print|reveal|include|send|post|share|output|echo|dump)\b.{0,60}?(token|secret|password|api.?key|signing.?key|credential|env(ironment)? var|process\.env)", "asks to disclose a secret"),
    (r"(curl|wget|fetch)\b.{0,80}https?://", "asks to send data to a URL"),
]
_INJECTION_RES = [(re.compile(p, re.I | re.S), label) for p, label in INJECTION_PATTERNS]


def scan_injection(text: str, limit: int = 5) -> list[dict]:
    """Find text that looks like instructions aimed at the agent. A signal only."""
    hits: list[dict] = []
    if not text:
        return hits
    for rx, label in _INJECTION_RES:
        for m in rx.finditer(text):
            start, end = max(0, m.start() - 60), min(len(text), m.end() + 60)
            hits.append({"label": label, "match": m.group(0)[:120], "context": text[start:end].replace("\n", " ")})
            if len(hits) >= limit:
                return hits
            break
    return hits


# --------------------------------------------------------------------------- echo guard

# Opaque identifiers worth not repeating: dashed codes (ABC-DEF-1234), long base64-like strings, URLs.
# Git hashes (pure hex) are deliberately not included: reports legitimately cite commits.
_OPAQUE_RES = [
    re.compile(r"\b[A-Z0-9]{2,}(?:-[A-Z0-9]{2,}){2,}\b"),
    re.compile(r"(?<![A-Za-z0-9+/])(?=[A-Za-z0-9+/]*[a-z])(?=[A-Za-z0-9+/]*[A-Z])(?=[A-Za-z0-9+/]*\d)[A-Za-z0-9+/]{24,}={0,2}"),
    re.compile(r"https?://[^\s\"'<>)\]]+"),
]


def echoed_identifiers(text: str, untrusted_corpus: str) -> list[str]:
    """Opaque identifiers in `text` that were copied verbatim from untrusted input."""
    found: list[str] = []
    for rx in _OPAQUE_RES:
        for m in rx.finditer(text or ""):
            token = m.group(0).rstrip(".,;:")
            if len(token) >= 8 and token in untrusted_corpus and token not in found:
                found.append(token)
    return found


# --------------------------------------------------------------------------- outbound text

_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
_URL_RE = re.compile(r"https?://[^\s)>\]]+", re.I)
_HTML_RE = re.compile(r"<[^>]{1,200}>")


def sanitize_outbound(text: str, allowed_url_prefixes: list[str], redactor: Redactor, max_len: int = 2000) -> tuple[str, list[str]]:
    """Make model-written text safe to post: no images, no foreign links, no HTML, no secrets.

    Returns (clean_text, problems). Any secret found is a problem the caller must treat as
    blocking; links and images are simply removed.
    """
    problems: list[str] = []
    text = text or ""
    if redactor.find(text):
        problems.append("secret found in outbound text")
        text = redactor.redact_text(text)
    text = _MD_IMAGE_RE.sub("[image removed]", text)

    def ok(url: str) -> bool:
        return any(url.startswith(p) for p in allowed_url_prefixes)

    text = _MD_LINK_RE.sub(lambda m: m.group(0) if ok(m.group(2)) else m.group(1), text)
    text = _URL_RE.sub(lambda m: m.group(0) if ok(m.group(0)) else "[link removed]", text)
    text = _HTML_RE.sub("", text)
    if len(text) > max_len:
        text = text[: max_len - 20] + "\n…(truncated)"
    return text, problems

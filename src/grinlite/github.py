"""GitHub Actions mode: find the failing commit in the runner's environment, run the normal
pipeline on the checkout, and deliver the result on GitHub.

Like `gitops.py`, everything that can act on GitHub is allowlisted here, in code:

- one `git push`, of the run's own `grinlite/fix-*` or `grinlite/rollback-*` branch (checked again by `gitops`),
  with the token given to that one git process through its environment, never written to `.git/config`;
- four REST calls: read a pull request, list open pull requests for a branch, open a pull request *from* a
  `grinlite/*` branch, and comment on a pull request.

There is no merge, approve, review, branch-delete, workflow or contents endpoint in this module.

GitHub text (PR title and body, workflow names) is untrusted: it reaches the pipeline as `Trigger.context`
and `Trigger.external_ci_log`, where intake runs it through the injection scanner like any other input.
Everything posted back is built by the harness and passed through `sanitize_outbound` (no secrets, no
foreign links or images, no HTML) with @mentions defused.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .gitops import FIX_BRANCH_RE, Git, GitError, safe_rev
from .pipeline import Outcome, Runner, Trigger
from .policy import PolicyError, Redactor, sanitize_outbound
from .report import HEADLINES, receipt_lines

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
BRANCH_RE = re.compile(r"^(?!-)(?!.*\.\.)[A-Za-z0-9._/-]{1,200}$")
SUPPORTED_EVENTS = {"push", "pull_request", "pull_request_target", "workflow_run", "workflow_dispatch"}
COMMENT_LIMIT = 60000  # GitHub's limit is 65536 characters

# (method, path pattern). `{repo}` is the repository this run belongs to; nothing else is reachable.
API_ALLOWLIST = [
    ("GET", r"/repos/{repo}/pulls"),
    ("GET", r"/repos/{repo}/pulls/\d+"),
    ("POST", r"/repos/{repo}/pulls"),
    ("POST", r"/repos/{repo}/issues/\d+/comments"),
]

Transport = Callable[[str, str, dict, bytes | None], tuple[int, Any]]


class GitHubError(Exception):
    pass


# ============================================================================== the event

@dataclass
class CIEvent:
    """What failed, read from GITHUB_* variables and the event payload."""
    repository: str
    event_name: str
    head_sha: str = ""
    head_branch: str = ""
    pr_number: int | None = None
    pr_title: str = ""
    pr_body: str = ""
    pr_base_sha: str = ""
    pr_base_ref: str = ""
    workflow_name: str = ""
    server_url: str = "https://github.com"
    api_url: str = "https://api.github.com"
    run_url: str = ""
    skip_reason: str = ""

    @property
    def repo_url(self) -> str:
        return f"{self.server_url}/{self.repository}"


def _repo_name(obj: Any) -> str:
    return (obj or {}).get("full_name", "") if isinstance(obj, dict) else ""


def read_event(env: dict[str, str] | None = None) -> CIEvent:
    """Parse the Actions environment. Anything Grinlite should not act on sets `skip_reason`."""
    env = env if env is not None else dict(os.environ)
    if env.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("`grinlite ci` runs inside GitHub Actions (GITHUB_ACTIONS is not 'true'). "
                         "Locally, use `grinlite watch`.")
    repo = env.get("GITHUB_REPOSITORY", "")
    if not REPO_RE.match(repo):
        raise SystemExit(f"GITHUB_REPOSITORY is missing or malformed: {repo!r}")
    payload: dict = {}
    if env.get("GITHUB_EVENT_PATH") and Path(env["GITHUB_EVENT_PATH"]).is_file():
        payload = json.loads(Path(env["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    server = env.get("GITHUB_SERVER_URL", "https://github.com").rstrip("/")
    ev = CIEvent(repository=repo, event_name=env.get("GITHUB_EVENT_NAME", ""), server_url=server,
                 api_url=env.get("GITHUB_API_URL", "https://api.github.com").rstrip("/"))
    if env.get("GITHUB_RUN_ID"):
        ev.run_url = f"{server}/{repo}/actions/runs/{env['GITHUB_RUN_ID']}"
    name = ev.event_name

    if name not in SUPPORTED_EVENTS:
        ev.skip_reason = f"event {name!r} is not handled (use push, pull_request, workflow_run or workflow_dispatch)"
        return ev

    if name == "workflow_run":
        wr = payload.get("workflow_run") or {}
        ev.head_sha, ev.head_branch = wr.get("head_sha", ""), wr.get("head_branch") or ""
        ev.workflow_name = str(wr.get("name", ""))
        if wr.get("conclusion") != "failure":
            ev.skip_reason = f"the triggering workflow concluded {wr.get('conclusion')!r}, not 'failure'"
            return ev
        head_repo = _repo_name(wr.get("head_repository"))
        if head_repo and head_repo != repo:
            ev.skip_reason = (f"the failing commit comes from the fork {head_repo}: Grinlite will not run a fork's "
                              "code in a job that holds a write token")
            return ev
        prs = [p for p in wr.get("pull_requests") or [] if isinstance(p, dict)]
        if prs:
            ev.pr_number = int(prs[0].get("number"))
            ev.pr_base_sha = ((prs[0].get("base") or {}).get("sha")) or ""
            ev.pr_base_ref = ((prs[0].get("base") or {}).get("ref")) or ""
    elif name in {"pull_request", "pull_request_target"}:
        pr = payload.get("pull_request") or {}
        head, base = pr.get("head") or {}, pr.get("base") or {}
        ev.head_sha, ev.head_branch = head.get("sha", ""), head.get("ref", "")
        ev.pr_number = pr.get("number")
        ev.pr_title, ev.pr_body = str(pr.get("title") or ""), str(pr.get("body") or "")
        ev.pr_base_sha, ev.pr_base_ref = base.get("sha", ""), base.get("ref", "")
        head_repo = _repo_name(head.get("repo"))
        if head_repo and head_repo != repo:
            ev.skip_reason = (f"pull request from the fork {head_repo}: its branch cannot be pushed to with this "
                              "repository's token, and its code is not run with a write token")
            return ev
    else:  # push, workflow_dispatch
        ref = env.get("GITHUB_REF", "")
        if ref.startswith("refs/tags/"):
            ev.skip_reason = "tag pushes are not handled"
            return ev
        ev.head_sha = (payload.get("after") if name == "push" else "") or env.get("GITHUB_SHA", "")
        ev.head_branch = env.get("GITHUB_REF_NAME", "") or ref.removeprefix("refs/heads/")

    if not SHA_RE.match(ev.head_sha or ""):
        ev.skip_reason = f"no usable commit sha in the event ({ev.head_sha!r})"
    elif ev.head_branch.startswith("grinlite/"):
        ev.skip_reason = f"{ev.head_branch} is Grinlite's own branch (loop guard)"
    elif ev.head_branch and not BRANCH_RE.match(ev.head_branch):
        ev.skip_reason = f"unusual branch name {ev.head_branch!r}"
    return ev


def choose_base(git: Git, ev: CIEvent) -> str:
    """The last commit believed green: the merge base for a pull request, else the failing commit's parent."""
    if ev.pr_base_sha and SHA_RE.match(ev.pr_base_sha):
        base = git.run("merge-base", ev.pr_base_sha, ev.head_sha, check=False).strip()
        if SHA_RE.match(base) and base != ev.head_sha:
            return base
    try:
        return git.run("rev-parse", f"{ev.head_sha}~1").strip()
    except GitError as exc:
        raise SystemExit(f"cannot find the parent of {ev.head_sha[:12]}: check out with `fetch-depth: 0` ({exc})")


# ============================================================================== the API

def _urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, Any]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw) if raw else None
        except ValueError:
            return exc.code, {"message": raw[:300].decode("utf-8", "replace")}


class GitHubAPI:
    def __init__(self, token: str, repository: str, api_url: str = "https://api.github.com",
                 transport: Transport | None = None):
        if not REPO_RE.match(repository):
            raise PolicyError(f"not a repository name: {repository!r}")
        self.token = token
        self.repo = repository
        self.api_url = api_url.rstrip("/")
        self.transport = transport or _urllib_transport
        self._allowed = [(m, re.compile("^" + p.replace("{repo}", re.escape(repository)) + "$")) for m, p in API_ALLOWLIST]

    def call(self, method: str, path: str, body: dict | None = None, query: dict | None = None) -> Any:
        if not any(m == method and rx.match(path) for m, rx in self._allowed):
            raise PolicyError(f"GitHub API call not allowed: {method} {path}")
        url = self.api_url + path + ("?" + urllib.parse.urlencode(query) if query else "")
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "grinlite", "Authorization": f"Bearer {self.token}"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        status, payload = self.transport(method, url, headers, data)
        if status >= 300:
            message = payload.get("message", "") if isinstance(payload, dict) else ""
            raise GitHubError(f"{method} {path}: HTTP {status} {message}".strip())
        return payload

    def get_pull(self, number: int) -> dict:
        return self.call("GET", f"/repos/{self.repo}/pulls/{int(number)}") or {}

    def open_pulls_for(self, branch: str) -> list[dict]:
        owner = self.repo.split("/")[0]
        return self.call("GET", f"/repos/{self.repo}/pulls", query={"state": "open", "head": f"{owner}:{branch}"}) or []

    def create_pull(self, head: str, base: str, title: str, body: str) -> dict:
        if not FIX_BRANCH_RE.match(head):
            raise PolicyError(f"pull requests are opened only from grinlite/fix-* or grinlite/rollback-* branches, not {head!r}")
        if not BRANCH_RE.match(base or "") or base.startswith("grinlite/"):
            raise PolicyError(f"not a usable base branch: {base!r}")
        req = {"head": head, "base": base, "title": title, "body": body, "draft": True,
               "maintainer_can_modify": True}
        try:
            return self.call("POST", f"/repos/{self.repo}/pulls", req)
        except GitHubError as exc:
            if "HTTP 422" not in str(exc) or "draft" not in str(exc).lower():
                raise
            req["draft"] = False  # plans without draft pull requests
            return self.call("POST", f"/repos/{self.repo}/pulls", req)

    def comment(self, number: int, body: str) -> dict:
        return self.call("POST", f"/repos/{self.repo}/issues/{int(number)}/comments", {"body": body})


# ============================================================================== outbound text

_MENTION_RE = re.compile(r"(?<![\w`])@(?=[A-Za-z0-9])")


def _defuse(text: str) -> str:
    """No @mentions (nobody gets pinged by text Grinlite did not write itself)."""
    return _MENTION_RE.sub("@​", text)


def _fence(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


@dataclass
class Comment:
    body: str
    withheld: bool = False
    problems: list[str] = field(default_factory=list)


def build_comment(out, ev: CIEvent, redactor: Redactor, branch_pushed: bool) -> Comment:
    """The receipt as Markdown for a PR comment, pull request body or job summary."""
    allowed = [ev.repo_url + "/"]
    problems: list[str] = []

    def clean(text: str, max_len: int = 4000) -> str:
        text, p = sanitize_outbound(text or "", allowed, redactor, max_len=max_len)
        problems.extend(p)
        return _defuse(text)

    headline = HEADLINES.get(out.outcome, out.outcome)
    lines = [f"### Grinlite: {headline}", "",
             f"**Outcome:** `{out.outcome}`: {clean(out.reason, 600)}",
             f"**Commit:** `{ev.head_sha[:12]}`" + (f" on `{ev.head_branch}`" if ev.head_branch else "")]
    if out.branch:
        if branch_pushed:
            target = ev.head_branch or ev.pr_base_ref
            link = f"{ev.repo_url}/compare/{target}...{out.branch}" if target and BRANCH_RE.match(target) else f"{ev.repo_url}/tree/{out.branch}"
            lines.append(f"**Branch:** [`{out.branch}`]({link}) (pushed, not merged: review it and merge it yourself)")
        else:
            lines.append(f"**Branch:** `{out.branch}` (created in the runner but not pushed)")
    receipt = receipt_lines(out.receipt or {})
    if receipt:
        lines += ["", "#### Receipt", "", "Checked by running code, not by trusting a model:", ""]
        lines += [clean(r, 1200) for r in receipt]
    if out.root_cause:
        lines += ["", "#### Root cause", "", clean(out.root_cause, 1500)]
    if out.summary:
        lines += ["", "#### Summary", "", clean(out.summary, 3000)]
    if out.concerns:
        lines += ["", "#### Concerns raised by the agent", ""] + [f"- {clean(c, 600)}" for c in out.concerns]
    if out.patch:
        patch = out.patch.strip()[:20000]
        if redactor.find(patch):
            problems.append("secret found in the patch")
        label = "Delivered patch" if out.outcome == "fixed" else "Patch (not delivered as a fix)"
        if out.branch.startswith("grinlite/rollback-"):
            label = "Culprit lines (the rollback branch undoes exactly these)"
        fence = _fence(patch)
        lines += ["", f"<details><summary>{label}</summary>", "", f"{fence}diff", patch, fence, "", "</details>"]
    footer = f"Run `{out.run_id}`: trace and report are attached to the workflow run as artifacts"
    footer += f" ([workflow run]({ev.run_url}))." if ev.run_url.startswith(ev.repo_url + "/") else "."
    lines += ["", "---", f"<sub>{footer} Grinlite never merges; it only pushes `grinlite/*` branches.</sub>"]

    if problems:
        body = "\n".join([
            f"### Grinlite: {headline}", "",
            f"**Outcome:** `{out.outcome}` · run `{out.run_id}`", "",
            "The detailed report was withheld from GitHub because it contained something that looked like a secret.",
            "The redacted trace is attached to the workflow run as an artifact.",
        ])
        return Comment(body, withheld=True, problems=sorted(set(problems)))
    body = "\n".join(lines)
    if len(body) > COMMENT_LIMIT:
        body = body[:COMMENT_LIMIT - 40] + "\n\n…(truncated; see the report artifact)"
    return Comment(body)


# ============================================================================== delivery

def push_auth_env(token: str, server_url: str) -> dict[str, str]:
    """Credentials for one git process, the way actions/checkout passes them, but never written to disk."""
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.{server_url}/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}


@dataclass
class Delivery:
    pushed: bool = False
    pr_number: int | None = None
    pr_url: str = ""
    comment_url: str = ""
    comment: Comment | None = None
    errors: list[str] = field(default_factory=list)


class Publisher:
    """Runner.publisher for GitHub Actions: push the branch, then comment or open a pull request."""

    def __init__(self, ev: CIEvent, api: GitHubAPI, repo_git: Git, redactor: Redactor, bus, token: str,
                 remote: str = "origin"):
        self.ev, self.api, self.git, self.redactor, self.bus = ev, api, repo_git, redactor, bus
        self.token, self.remote = token, remote
        self.delivery = Delivery()

    def __call__(self, out) -> None:
        d = self.delivery
        if out.branch:
            d.pushed = self._push(out.branch)
        d.pr_number = self.ev.pr_number
        if d.pr_number is None and self.ev.head_branch:
            try:
                pulls = self.api.open_pulls_for(self.ev.head_branch)
                if pulls:
                    d.pr_number = int(pulls[0]["number"])
            except (GitHubError, PolicyError, KeyError, ValueError) as exc:
                self._error("list pull requests", exc)
        d.comment = build_comment(out, self.ev, self.redactor, d.pushed)
        if d.comment.withheld:
            self.bus.emit("deliver.withheld", problems=d.comment.problems,
                          note="the report contained a secret: only a minimal notice is posted")
        try:
            if d.pr_number is not None:
                res = self.api.comment(d.pr_number, d.comment.body)
                d.comment_url = (res or {}).get("html_url", "")
                self.bus.emit("deliver.github_comment", pr=d.pr_number, url=d.comment_url)
            elif d.pushed and self.ev.head_branch:
                title = f"Grinlite: {'fix' if out.branch.startswith('grinlite/fix-') else 'rollback'} for the failing build at {self.ev.head_sha[:7]}"
                res = self.api.create_pull(out.branch, self.ev.head_branch, title, d.comment.body)
                d.pr_url = (res or {}).get("html_url", "")
                self.bus.emit("deliver.github_pull_request", head=out.branch, base=self.ev.head_branch, url=d.pr_url,
                              note="draft pull request opened; merging is a human decision")
            else:
                self.bus.emit("deliver.github_none", note="no pull request to comment on and no branch to propose; "
                              "the receipt is in the job summary")
        except (GitHubError, PolicyError) as exc:
            self._error("post to GitHub", exc)

    def _push(self, branch: str) -> bool:
        auth: dict[str, str] = {}
        key = f"http.{self.ev.server_url}/.extraheader"
        if not self.git.run("config", "--get-all", key, check=False).strip():
            auth = push_auth_env(self.token, self.ev.server_url)  # else actions/checkout persisted its own
        try:
            self.git.run("push", self.remote, f"{branch}:refs/heads/{branch}", extra_env=auth, timeout=120)
        except (GitError, PolicyError) as exc:
            self._error(f"push {branch}", exc)
            return False
        self.bus.emit("deliver.pushed", branch=branch, remote=self.remote, repository=self.ev.repository,
                      note="only this grinlite/* branch was pushed; nothing was merged")
        return True

    def _error(self, what: str, exc: Exception) -> None:
        msg = self.redactor.redact_text(f"{what}: {type(exc).__name__}: {exc}")
        self.delivery.errors.append(msg)
        self.bus.emit("deliver.github_error", error=msg)


# ============================================================================== runner outputs

def write_outputs(env: dict[str, str], values: dict[str, str], summary: str = "") -> None:
    """`$GITHUB_OUTPUT` for later steps and `$GITHUB_STEP_SUMMARY` for the run page."""
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            for k, v in values.items():
                fh.write(f"{k}={str(v).replace(chr(10), ' ').replace(chr(13), ' ')}\n")
    if summary and env.get("GITHUB_STEP_SUMMARY"):
        with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(summary.rstrip() + "\n")


def ci_log_note(ev: CIEvent) -> str:
    """What the pipeline knows about the CI failure when no log file is given (untrusted: names are user text)."""
    what = f"workflow '{ev.workflow_name}'" if ev.workflow_name else "the test step"
    return f"GitHub Actions: {what} failed for commit {ev.head_sha} on {ev.head_branch or 'a detached ref'}."


# ============================================================================== one CI run

async def run_ci(ev: CIEvent, env: dict[str, str], repo: Path, runner: Runner, api: GitHubAPI, token: str,
                 test_cmd: list[str], ci_log: str = "", base: str | None = None) -> tuple[Outcome, Delivery]:
    """Run the normal pipeline on the checkout of the failing commit, then deliver on GitHub."""
    git = Git(repo)
    try:
        git.run("cat-file", "-e", f"{ev.head_sha}^{{commit}}")
    except GitError:
        raise SystemExit(f"commit {ev.head_sha[:12]} is not in the checkout at {repo}: use actions/checkout "
                         "with `fetch-depth: 0` and `ref` set to the failing commit")
    if ev.pr_number is not None and not (ev.pr_title or ev.pr_body):
        try:  # workflow_run payloads carry the PR number only
            pr = api.get_pull(ev.pr_number)
            ev.pr_title, ev.pr_body = str(pr.get("title") or ""), str(pr.get("body") or "")
        except (GitHubError, PolicyError) as exc:
            runner.bus.emit("intake.github_error", error=runner.redactor.redact_text(str(exc)))
    base_rev = safe_rev(base) if base else choose_base(git, ev)
    trigger = Trigger(
        repo=repo, head_rev=ev.head_sha, base_rev=base_rev, kind="github",
        source=f"GitHub Actions ({ev.event_name}) on {ev.repository}" + (f" PR #{ev.pr_number}" if ev.pr_number else ""),
        test_cmd=test_cmd, test_env={},
        external_ci_log=ci_log or ci_log_note(ev),
        # untrusted: intake runs both through the injection scanner, and the model sees them only in full mode
        context={k: v for k, v in {"title": ev.pr_title, "description": ev.pr_body}.items() if v.strip()},
    )
    publisher = Publisher(ev, api, git, runner.redactor, runner.bus, token)
    runner.publisher = publisher
    task = asyncio.ensure_future(runner.run(trigger))
    runner.ks.register_task(task)
    out = await task
    d = publisher.delivery
    write_outputs(env, {
        "outcome": out.outcome, "run-id": out.run_id, "branch": out.branch if d.pushed else "",
        "pushed": "true" if d.pushed else "false", "pr-url": d.pr_url, "comment-url": d.comment_url,
        "report": out.report, "trace": out.trace,
    }, summary=d.comment.body if d.comment else f"### Grinlite: {out.outcome}\n\n{out.reason}")
    return out, d

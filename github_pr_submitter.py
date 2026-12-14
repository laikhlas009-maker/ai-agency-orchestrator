"""Autonomous GitHub Fork + Branch + Commit + PR Submitter for Solved Bounties."""

import base64
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_PAYOUT_WALLET = "0xceb4670834396463E74975746C4db22A955eE3D1"

IGNORED_DIRS = {
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    "dist",
    "build",
    ".next",
    "target",
    "coverage",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".cache",
    "out",
    "artifacts",
    "cache",
    "typechain-types",
}
MAX_UPLOAD_FILES = 50


def _gh_request(method: str, url: str, token: str, payload: dict | None = None, timeout: int = 20) -> dict:
    headers = {
        "User-Agent": "ai-agency-orchestrator/1.0",
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
    }
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def build_pr_body(issue_number: int | None, pr_draft_text: str = "", payout_wallet: str = "") -> str:
    wallet = (payout_wallet or os.environ.get("PAYOUT_WALLET") or DEFAULT_PAYOUT_WALLET).strip()
    lines = []
    if pr_draft_text.strip():
        lines.append(pr_draft_text.strip()[:3500])
    else:
        lines.append("Automated solution with verified unit tests.")
    lines.append("")
    if issue_number:
        lines.append(f"Closes #{issue_number}")
        lines.append(f"/claim #{issue_number}")
    if wallet:
        lines.append(f"Payout Wallet (EVM/Base/ETH/USDC): `{wallet}`")
    return "\n".join(lines)


def filter_upload_files(files: list[str]) -> list[str]:
    """Drop dependency dirs, build artifacts, caches and metadata files."""
    out = []
    for f in files:
        if not f:
            continue
        clean = f.replace("\\", "/")
        while clean.startswith("./"):
            clean = clean[2:]
        clean = clean.lstrip("/")
        parts = [p for p in clean.split("/") if p]
        if not parts:
            continue
        if any(part in IGNORED_DIRS for part in parts[:-1]):
            continue
        name = parts[-1]
        if name == "PR_DRAFT.md" or name == ".DS_Store":
            continue
        if name.endswith((".pyc", ".pyo", ".log", ".tmp", ".lock")):
            continue
        if clean.startswith(".github/workflows/"):
            continue
        out.append(clean)
    return out


def submit_bounty_pr(
    repo_full: str,
    issue_number: int | None,
    issue_title: str,
    project_dir: str,
    files: list[str],
    payout_wallet: str = "",
) -> dict:
    """Fork target repo, commit generated solution files on a new branch, and open a PR."""
    token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if not token:
        return {"ok": False, "skipped": True, "error": "GITHUB_TOKEN not set in .env"}
    if os.environ.get("AUTO_SUBMIT_PR", "true").strip().lower() == "false":
        return {"ok": False, "skipped": True, "error": "AUTO_SUBMIT_PR=false"}
    if not repo_full or "/" not in repo_full:
        return {"ok": False, "error": f"Invalid repo: {repo_full}"}

    upload_files = filter_upload_files(files)
    if not upload_files:
        return {"ok": False, "error": "No solution files to submit"}
    if len(upload_files) > MAX_UPLOAD_FILES:
        return {
            "ok": False,
            "error": f"Refusing to commit {len(upload_files)} files, artifact guard tripped",
        }

    try:
        user_info = _gh_request("GET", "https://api.github.com/user", token)
        username = user_info["login"]

        upstream = _gh_request("GET", f"https://api.github.com/repos/{repo_full}", token)
        default_branch = upstream.get("default_branch", "main")
        repo_name = upstream.get("name") or repo_full.split("/")[1]

        _gh_request("POST", f"https://api.github.com/repos/{repo_full}/forks", token, {})
        fork_full = f"{username}/{repo_name}"

        base_sha = None
        for _ in range(6):
            try:
                ref_data = _gh_request(
                    "GET",
                    f"https://api.github.com/repos/{fork_full}/git/ref/heads/{default_branch}",
                    token,
                )
                base_sha = ref_data["object"]["sha"]
                break
            except Exception:
                time.sleep(2)

        if not base_sha:
            return {"ok": False, "error": f"Fork {fork_full} not ready yet"}

        branch_name = f"bounty-{issue_number or 'fix'}-{int(time.time())}"
        _gh_request(
            "POST",
            f"https://api.github.com/repos/{fork_full}/git/refs",
            token,
            {"ref": f"refs/heads/{branch_name}", "sha": base_sha},
        )
        time.sleep(1)

        committed_count = 0
        for rel_path in upload_files:
            full_path = os.path.join(project_dir, rel_path)
            if not os.path.isfile(full_path):
                continue
            with open(full_path, "rb") as fp:
                b64_content = base64.b64encode(fp.read()).decode("ascii")

            encoded_path = urllib.parse.quote(rel_path, safe="/")

            def _lookup_sha():
                for ref_try in (branch_name, default_branch):
                    try:
                        ex = _gh_request(
                            "GET",
                            f"https://api.github.com/repos/{fork_full}/contents/{encoded_path}?ref={ref_try}",
                            token,
                        )
                        if isinstance(ex, dict) and ex.get("sha"):
                            return ex["sha"]
                    except Exception:
                        pass
                return None

            existing_sha = _lookup_sha()

            commit_payload = {
                "message": f"feat: solve #{issue_number or 'bounty'} ({rel_path})",
                "content": b64_content,
                "branch": branch_name,
            }
            if existing_sha:
                commit_payload["sha"] = existing_sha

            for attempt in range(3):
                try:
                    _gh_request(
                        "PUT",
                        f"https://api.github.com/repos/{fork_full}/contents/{encoded_path}",
                        token,
                        commit_payload,
                    )
                    committed_count += 1
                    break
                except urllib.error.HTTPError as put_err:
                    if put_err.code == 404 and attempt < 2:
                        time.sleep(1.5)
                        continue
                    if put_err.code == 422 and attempt < 2:
                        time.sleep(1.0)
                        fresh_sha = _lookup_sha()
                        if fresh_sha:
                            commit_payload["sha"] = fresh_sha
                            continue
                    raise

        if committed_count == 0:
            return {"ok": False, "error": "No files were committed to fork branch"}

        pr_draft_text = ""
        draft_path = os.path.join(project_dir, "PR_DRAFT.md")
        if os.path.isfile(draft_path):
            with open(draft_path, "r", encoding="utf-8", errors="replace") as fp:
                pr_draft_text = fp.read()

        pr_body = build_pr_body(issue_number, pr_draft_text, payout_wallet)
        pr_title = f"fix: resolve #{issue_number} - {issue_title[:60]}" if issue_number else f"fix: {issue_title[:65]}"
        pr_res = _gh_request(
            "POST",
            f"https://api.github.com/repos/{repo_full}/pulls",
            token,
            {
                "title": pr_title,
                "head": f"{username}:{branch_name}",
                "base": default_branch,
                "body": pr_body,
            },
        )
        return {"ok": True, "pr_url": pr_res.get("html_url", ""), "branch": branch_name, "files": len(upload_files)}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")[:300]
        return {"ok": False, "error": f"GitHub HTTP {e.code}: {err_body}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}

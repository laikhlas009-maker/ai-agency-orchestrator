"""Zero-Touch Autonomous Company Autopilot (High-Win-Rate Bounty Hunter + Self-Ideation)."""

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from company_ceo import _parse_json_loose, handle_ceo_message
from company_workspace import PROJECTS_DIR, list_project_files, load_memory, save_memory
from github_pr_submitter import submit_bounty_pr
from orchestrator import DEFAULT_MODEL, chat_completion


def _gh_headers() -> dict:
    gh_token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    h = {"User-Agent": "ai-agency-orchestrator/1.0", "Accept": "application/vnd.github+json"}
    if gh_token:
        h["Authorization"] = f"Bearer {gh_token}"
    return h


def _http_get_json(url: str, headers: dict | None = None, timeout: int = 15):
    req = urllib.request.Request(url, headers=headers or _gh_headers(), method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace").strip()
        return json.loads(raw) if raw else {}


def _http_get_text(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "ai-agency-orchestrator/1.0"}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_open_bounties(limit: int = 10) -> list[dict]:
    """Fetch recent open bounty issues from GitHub (both low and high competition)."""
    exclusions = "-repo:Ikalus1988/MisakaNet -repo:relayhop/sn-monetization-runtime -repo:oven-sh/bun -repo:zhangjiayang6835-cyber/bounty-plaza -repo:alfrexo95/bounty-bot -repo:WholeTroutMedia/protocol-conformance-relay -repo:WholeTroutMedia/agent-conformance-quarantine -repo:PhanKhoa95/oss-bot-trap-benchmark -repo:dmarzzz/bounty-tmplpath -repo:ClankerNation/OpenAgents -label:intern"
    queries = [
        f'language:python label:bounty state:open is:issue no:assignee {exclusions}',
        f'language:typescript label:bounty state:open is:issue no:assignee {exclusions}',
        f'label:"💎 Bounty" state:open is:issue no:assignee {exclusions}',
        f'label:bounty state:open is:issue no:assignee {exclusions}',
    ]
    seen_urls = set()
    repo_counts = {}
    results = []

    for q in queries:
        try:
            url = (
                "https://api.github.com/search/issues?q="
                + urllib.parse.quote(q)
                + f"&sort=updated&order=desc&per_page={limit}"
            )
            data = _http_get_json(url)
            for item in data.get("items", []):
                html_url = item.get("html_url", "")
                if not html_url or html_url in seen_urls:
                    continue
                title_l = (item.get("title") or "").lower()
                body_l = (item.get("body") or "").lower()
                repo_api = item.get("repository_url", "")
                repo_full_check = repo_api.replace("https://api.github.com/repos/", "").lower()
                skip_repos = (
                    "relayhop/sn-monetization-runtime",
                    "ikalus1988/misakanet",
                    "oven-sh/bun",
                    "zhangjiayang6835-cyber/bounty-plaza",
                    "alfrexo95/bounty-bot",
                    "wholetroutmedia/",
                    "oss-bot-trap",
                    "bounty-tmplpath",
                    "clankernation/openagents",
                )
                if any(sr in repo_full_check for sr in skip_repos):
                    continue
                comments = int(item.get("comments", 0))
                if comments > 25:
                    continue
                label_names = " ".join((l.get("name") or "").lower() for l in item.get("labels", []))
                has_bounty_signal = (
                    "bounty" in label_names
                    or "algora" in label_names
                    or "reward" in label_names
                    or "algora.io/bounties" in body_l
                    or "[bounty]" in title_l
                )
                if not has_bounty_signal:
                    continue
                if "intern" in label_names or "[intern]" in title_l:
                    continue
                skip_phrases = (
                    "[radar]",
                    "[alert]",
                    "[bot]",
                    "[digest]",
                    "sn open bounty",
                    "open_bounty",
                    "new bounty detected",
                    "no pull request is needed",
                    "no pr is needed",
                    "posted as a comment on each question",
                    "answer 2 linked question",
                    "answer 1 linked question",
                    "answer 3 linked question",
                    "[question]",
                    "screenshot of each",
                    "shows a screenshot",
                    "screen recording",
                    "record a video",
                    "bounty policy: not funded",
                    "automated ci regression mirror",
                    "automated ci conformance runner",
                    "bot-trap",
                    "honeypot",
                    "recount_grimm_",
                    "recount_bot_",
                )
                if any(p in title_l or p in body_l for p in skip_phrases):
                    continue
                repo_api = item.get("repository_url", "")
                repo_full = repo_api.replace("https://api.github.com/repos/", "")
                if repo_counts.get(repo_full_check, 0) >= 2:
                    continue
                repo_counts[repo_full_check] = repo_counts.get(repo_full_check, 0) + 1
                seen_urls.add(html_url)
                comments = int(item.get("comments", 0))
                results.append(
                    {
                        "id": str(item.get("id")),
                        "number": item.get("number"),
                        "repo": repo_full,
                        "title": item.get("title", ""),
                        "url": html_url,
                        "body": (item.get("body") or "")[:1600],
                        "comments": comments,
                    }
                )
        except Exception:
            continue
    return results[:limit]


def fetch_issue_competition(repo_full: str, issue_number: int | None) -> str:
    """Read existing issue comments so agents spot gaps/rejections in competitor attempts."""
    if not repo_full or not issue_number:
        return ""
    try:
        comments = _http_get_json(
            f"https://api.github.com/repos/{repo_full}/issues/{issue_number}/comments?per_page=8"
        )
        if not isinstance(comments, list) or not comments:
            return "Competitor Activity: No comments yet (first-mover advantage)."
        lines = []
        for c in comments[-6:]:
            user = (c.get("user") or {}).get("login", "unknown")
            body = (c.get("body") or "").replace("\n", " ")[:240]
            lines.append(f"- @{user}: {body}")
        return "Existing Issue Comments / Competitor Attempts:\n" + "\n".join(lines)
    except Exception:
        return ""


def fetch_repo_context(repo_full: str, issue_text: str = "") -> str:
    """Fetch real repo tree + README + up to 2 relevant source files."""
    if not repo_full or "/" not in repo_full:
        return ""
    parts = []
    try:
        repo_meta = _http_get_json(f"https://api.github.com/repos/{repo_full}")
        default_branch = repo_meta.get("default_branch", "main")
        tree_data = _http_get_json(
            f"https://api.github.com/repos/{repo_full}/git/trees/{default_branch}?recursive=1"
        )
        paths = [t["path"] for t in tree_data.get("tree", []) if t.get("type") == "blob"][:50]
        if paths:
            parts.append("Repo Files:\n" + "\n".join(f"- {p}" for p in paths))
        for readme_name in ("README.md", "readme.md"):
            if readme_name in paths:
                raw_url = f"https://raw.githubusercontent.com/{repo_full}/{default_branch}/{readme_name}"
                parts.append("README Snippet:\n" + _http_get_text(raw_url)[:1200])
                break

        issue_lower = issue_text.lower()
        code_exts = (".py", ".ts", ".js", ".sol", ".rs", ".go")
        candidates = [
            p for p in paths
            if p.endswith(code_exts) and (p.lower() in issue_lower or os.path.basename(p).lower() in issue_lower)
        ]
        if not candidates:
            candidates = [p for p in paths if p.endswith(code_exts) and "test" not in p.lower()][:2]
        for src_path in candidates[:2]:
            raw_url = f"https://raw.githubusercontent.com/{repo_full}/{default_branch}/{src_path}"
            parts.append(f"Source File ({src_path}):\n" + _http_get_text(raw_url)[:1500])
    except Exception:
        pass
    return "\n\n".join(parts)


def is_bounty_claimed(repo_full: str, issue_number: int | None) -> bool:
    """Return True if another contributor already claimed the bounty in comments."""
    if not repo_full or not issue_number:
        return False
    owner_l = repo_full.split("/")[0].lower()
    claim_phrases = (
        "pull request submitted",
        "opened a pr",
        "submitted a pr",
        "created a pr",
        "/pull/",
        "pr #",
    )
    try:
        comments = _http_get_json(
            f"https://api.github.com/repos/{repo_full}/issues/{issue_number}/comments?per_page=15"
        )
        if not isinstance(comments, list):
            return False
        for c in comments:
            user_l = ((c.get("user") or {}).get("login") or "").lower()
            is_owner = user_l == owner_l
            is_bot = user_l.endswith("[bot]")
            if is_owner or is_bot:
                continue
            body_l = (c.get("body") or "").lower()
            if any(p in body_l for p in claim_phrases):
                return True
    except Exception:
        pass
    return False


def pick_best_bounty(api_key: str, bounties: list[dict], seen_ids: list[str], model: str) -> dict | None:
    candidates = [b for b in bounties if b["id"] not in seen_ids]
    fresh = []
    for b in candidates:
        if b.get("comments", 0) > 0 and is_bounty_claimed(b["repo"], b.get("number")):
            continue
        fresh.append(b)
        if len(fresh) >= 12:
            break
    if not fresh:
        return None
    brief = "\n".join(
        f"- id={b['id']} | repo={b['repo']} | title={b['title']} | comments={b['comments']} | url={b['url']}\n  snippet: {b['body'][:260].replace(chr(10), ' ')}"
        for b in fresh[:12]
    )
    prompt = (
        "You are the CTO & CEO of an elite 12-agent software company aiming to WIN code bounties via GitHub Pull Requests. "
        "NEVER pick Q&A/FAQ/comment-only issues, automated radar/bot alert issues (e.g. [radar], SN open bounty), issues that say no PR is needed, "
        "or massive architectural/runtime features (e.g. adding HTTP/3 or WebTransport to a compiler/runtime) that would require mocking or stubbing core functionality. "
        "Pick ONE concrete, self-contained open GitHub bounty with clear technical specs where a real, complete, tested implementation (not a stub or mock) "
        "can win in one PR. Return {\"pick_id\": null} if none qualify.\n"
        'Respond ONLY with JSON: {"pick_id": "string_or_null", "reason": "1 line"}'
    )
    try:
        res = chat_completion(
            api_key,
            [{"role": "system", "content": prompt}, {"role": "user", "content": brief}],
            model=model,
            temperature=0.2,
            max_tokens=300,
        )
        data = _parse_json_loose(res["content"])
        raw_pick = data.get("pick_id")
        if raw_pick is None:
            return None
        pick_id = str(raw_pick).strip()
        if not pick_id or pick_id.lower() == "null":
            return None
        for b in fresh:
            if b["id"] == pick_id:
                return b
    except Exception:
        pass
    return fresh[0]


def generate_autonomous_mission(api_key: str, mem: dict, model: str) -> str:
    """CEO + Product + Quant invent a new self-initiated project or upgrade an existing one."""
    existing = [
        f"- {slug}: {p.get('title')} ({len(p.get('files', []))} files)"
        for slug, p in list(mem.get("projects", {}).items())[-10:]
    ]
    prompt = (
        "You are the Autonomous AI Company CEO. The Founder wants zero manual intervention: "
        "the company must invent its own high-value, buildable software/crypto/automation products, "
        "write real working Python code + tests, and verify them.\n\n"
        f"Existing Projects:\n{chr(10).join(existing) or '(none yet)'}\n\n"
        "Invent ONE concrete, self-contained mission for your engineering & quant teams right now "
        "(for example: a Base/EVM gas & arbitrage monitor, a GitHub bounty scanner CLI, a crypto backtester, "
        "or an API microservice). Avoid duplicating existing projects.\n"
        'Respond ONLY with JSON: {"mission": "clear 2-3 sentence build instruction", "idea_title": "Short Title"}'
    )
    res = chat_completion(
        api_key,
        [{"role": "system", "content": prompt}, {"role": "user", "content": "Generate next autonomous company mission."}],
        model=model,
        temperature=0.7,
        max_tokens=400,
    )
    try:
        data = _parse_json_loose(res["content"])
        return data.get("mission") or "Build a self-contained Python CLI crypto price alert and backtest tool with unit tests."
    except Exception:
        return "Build a self-contained Python CLI crypto price alert and backtest tool with unit tests."


def run_autopilot_cycle(api_key: str, model: str = DEFAULT_MODEL, notify_cb=None) -> dict:
    """Execute one full autonomous cycle: hunt bounty OR self-ideate, build, test, and report."""
    mem = load_memory()
    ap = mem.setdefault("autopilot", {"cycle_count": 0, "seen_bounties": [], "last_run": ""})
    ap["cycle_count"] = int(ap.get("cycle_count", 0)) + 1
    cycle_num = ap["cycle_count"]
    save_memory(mem)

    bounties = fetch_open_bounties(limit=24)
    chosen_bounty = pick_best_bounty(api_key, bounties, ap.get("seen_bounties", []), model)

    if chosen_bounty:
        ap.setdefault("seen_bounties", []).append(chosen_bounty["id"])
        ap["seen_bounties"] = ap["seen_bounties"][-100:]
        ap["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_memory(mem)

        comp_ctx = fetch_issue_competition(chosen_bounty["repo"], chosen_bounty.get("number"))
        repo_ctx = fetch_repo_context(chosen_bounty["repo"], chosen_bounty["title"] + "\n" + chosen_bounty["body"])
        mission = (
            f"Top-Tier Bounty Win Execution #{cycle_num}: Solve GitHub issue '{chosen_bounty['title']}' "
            f"in repo {chosen_bounty['repo']} ({chosen_bounty['url']}).\n"
            f"Issue details:\n{chosen_bounty['body']}\n\n"
            f"{comp_ctx}\n\n"
            f"{repo_ctx}\n\n"
            "Requirements to BEAT ALL COMPETITORS and WIN this bounty:\n"
            "1. Assign CTO/Architect + Builder (Backend/Frontend/SmartContract) + Security + QA + TechWriter.\n"
            "2. Address any gaps or maintainer feedback visible in competitor comments.\n"
            "3. Produce clean, idiomatic, edge-case-safe code matching the real source files.\n"
            "4. Include thorough unittest/pytest tests and verify `python3 -m unittest` passes.\n"
            "5. Write PR_DRAFT.md with exact changes, benchmarks/test output, and maintainer checklist.\n"
        )
        mode = "bounty"
    else:
        ap["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_memory(mem)
        mission = generate_autonomous_mission(api_key, mem, model)
        mode = "self_ideation"

    forced_slug = None
    if chosen_bounty:
        repo_part = re.sub(r"[^a-z0-9]+", "-", chosen_bounty.get("repo", "bounty").lower()).strip("-")
        num_part = chosen_bounty.get("number") or cycle_num
        forced_slug = f"bounty-{repo_part[:28]}-{num_part}-{cycle_num}"
    report = handle_ceo_message(api_key, mission, model=model, project_slug=forced_slug)
    pr_status_line = ""
    if chosen_bounty:
        m = re.search(r"\(company_data/projects/([^)]+)\)", report)
        slug = m.group(1) if m else ""
        if slug:
            project_dir = os.path.join(PROJECTS_DIR, slug)
            files = list_project_files(slug)
            stub_markers = (
                "mocked over",
                "replace stubs with real",
                "minimal http/3",
                "stub implementation",
                "api stub",
                "placeholder implementation",
            )
            code_files = [
                fn for fn in files
                if fn.endswith((".py", ".ts", ".js", ".go", ".rs", ".sol")) and not fn.startswith("test")
            ]
            report_l = report.lower()
            if (not code_files) or any(m in report_l for m in stub_markers):
                pr_status_line = "PR Auto-Submit: Blocked (solution is a stub/mock or missing real code files)\n"
            else:
                pr_res = submit_bounty_pr(
                    chosen_bounty["repo"],
                    chosen_bounty.get("number"),
                    chosen_bounty["title"],
                    project_dir,
                    files,
                )
                if pr_res.get("ok"):
                    pr_status_line = f"Live PR Submitted: {pr_res['pr_url']}\n"
                elif pr_res.get("skipped"):
                    pr_status_line = "PR Auto-Submit: Skipped (add GITHUB_TOKEN to .env to auto-open PRs)\n"
                else:
                    pr_status_line = f"PR Auto-Submit Error: {pr_res.get('error', 'unknown')}\n"

    header = (
        f"🤖 Autopilot Cycle #{cycle_num} ({'Bounty Hunter' if mode == 'bounty' else 'Self-Ideation'})\n"
    )
    if chosen_bounty:
        header += f"Target: {chosen_bounty['url']}\n{pr_status_line}\n"
    else:
        header += "\n"

    full_msg = header + report
    if notify_cb:
        notify_cb(full_msg)

    return {"cycle": cycle_num, "mode": mode, "report": full_msg}


class AutopilotDaemon:
    """Background daemon that runs autonomous company cycles on a schedule."""

    def __init__(self, api_key: str, model: str, interval_minutes: int, notify_cb):
        self.api_key = api_key
        self.model = model
        self.interval_sec = max(300, int(interval_minutes) * 60)
        self.notify_cb = notify_cb
        self.enabled = (os.environ.get("AUTOPILOT_ENABLED", "true").strip().lower() != "false")
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def trigger_now(self) -> dict:
        with self._lock:
            return run_autopilot_cycle(self.api_key, model=self.model, notify_cb=self.notify_cb)

    def _loop(self) -> None:
        if self._stop.wait(15):
            return
        while not self._stop.is_set():
            if self.enabled:
                try:
                    self.trigger_now()
                except Exception as e:
                    if self.notify_cb:
                        self.notify_cb(f"⚠️ Autopilot cycle error: {e}")
            if self._stop.wait(self.interval_sec):
                break

"""Zero-Touch Autonomous Company Autopilot (Bounty Hunter + Self-Ideation Loop)."""

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from agents import AGENT_MAP
from company_ceo import _parse_json_loose, handle_ceo_message
from company_workspace import (
    list_project_files,
    load_memory,
    run_project_command,
    save_memory,
    slugify,
    write_project_file,
)
from orchestrator import DEFAULT_MODEL, chat_completion


def _http_get_json(url: str, headers: dict | None = None, timeout: int = 15) -> dict:
    req_headers = {"User-Agent": "ai-agency-orchestrator/1.0", "Accept": "application/vnd.github+json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_open_bounties(limit: int = 8) -> list[dict]:
    """Fetch recent open bounty issues from GitHub (Algora / bounty labels)."""
    queries = [
        "label:bounty state:open is:issue no:assignee",
        '"algora.io/bounties" state:open is:issue',
    ]
    seen_urls = set()
    results = []
    gh_token = (os.environ.get("GITHUB_TOKEN") or "").strip()
    headers = {"Authorization": f"Bearer {gh_token}"} if gh_token else {}

    for q in queries:
        try:
            url = (
                "https://api.github.com/search/issues?q="
                + urllib.parse.quote(q)
                + f"&sort=updated&order=desc&per_page={limit}"
            )
            data = _http_get_json(url, headers=headers)
            for item in data.get("items", []):
                html_url = item.get("html_url", "")
                if not html_url or html_url in seen_urls:
                    continue
                seen_urls.add(html_url)
                repo_api = item.get("repository_url", "")
                repo_full = repo_api.replace("https://api.github.com/repos/", "")
                results.append(
                    {
                        "id": str(item.get("id")),
                        "number": item.get("number"),
                        "repo": repo_full,
                        "title": item.get("title", ""),
                        "url": html_url,
                        "body": (item.get("body") or "")[:1200],
                        "comments": item.get("comments", 0),
                    }
                )
        except Exception:
            continue
    return results[:limit]


def pick_best_bounty(api_key: str, bounties: list[dict], seen_ids: list[str], model: str) -> dict | None:
    fresh = [b for b in bounties if b["id"] not in seen_ids]
    if not fresh:
        return None
    brief = "\n".join(
        f"- id={b['id']} | repo={b['repo']} | title={b['title']} | comments={b['comments']} | url={b['url']}\n  snippet: {b['body'][:220].replace(chr(10), ' ')}"
        for b in fresh[:6]
    )
    prompt = (
        "You are the CTO & CEO of an autonomous AI software company. "
        "Pick ONE open GitHub bounty that is realistic to solve cleanly with code/tests, "
        "or return {\"pick_id\": null} if none are clear/actionable.\n"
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
        pick_id = str(data.get("pick_id") or "").strip()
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
        "Respond ONLY with JSON: {\"mission\": \"clear 2-3 sentence build instruction\", \"idea_title\": \"Short Title\"}"
    )
    res = chat_completion(
        api_key,
        [{"role": "system", "content": prompt}, {"role": "user", "content": "Generate next autonomous company mission."}],
        model=model,
        temperature=0.7,
        max_tokens=400,
    )
    data = _parse_json_loose(res["content"])
    return data.get("mission") or "Build a self-contained Python CLI crypto price alert and backtest tool with unit tests."


def run_autopilot_cycle(api_key: str, model: str = DEFAULT_MODEL, notify_cb=None) -> dict:
    """Execute one full autonomous cycle: hunt bounty OR self-ideate, build, test, and report."""
    mem = load_memory()
    ap = mem.setdefault("autopilot", {"cycle_count": 0, "seen_bounties": [], "last_run": ""})
    ap["cycle_count"] = int(ap.get("cycle_count", 0)) + 1
    cycle_num = ap["cycle_count"]
    save_memory(mem)

    chosen_bounty = None
    if cycle_num % 2 == 1:
        bounties = fetch_open_bounties(limit=8)
        chosen_bounty = pick_best_bounty(api_key, bounties, ap.get("seen_bounties", []), model)

    if chosen_bounty:
        ap.setdefault("seen_bounties", []).append(chosen_bounty["id"])
        ap["seen_bounties"] = ap["seen_bounties"][-100:]
        ap["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_memory(mem)

        mission = (
            f"Autonomous Bounty Execution #{cycle_num}: Solve GitHub issue '{chosen_bounty['title']}' "
            f"in repo {chosen_bounty['repo']} ({chosen_bounty['url']}).\n"
            f"Issue details:\n{chosen_bounty['body'][:800]}\n\n"
            "Create a clean solution, reproduction/unit tests, and a PR_DRAFT.md explaining the fix in the project workspace, "
            "and run tests to verify."
        )
        mode = "bounty"
    else:
        ap["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_memory(mem)
        mission = generate_autonomous_mission(api_key, mem, model)
        mode = "self_ideation"

    report = handle_ceo_message(api_key, mission, model=model)
    header = (
        f"🤖 Autopilot Cycle #{cycle_num} ({'Bounty Hunter' if mode == 'bounty' else 'Self-Ideation'})\n"
    )
    if chosen_bounty:
        header += f"Target: {chosen_bounty['url']}\n\n"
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

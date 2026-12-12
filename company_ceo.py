"""Autonomous AI Company CEO & Department Execution Engine."""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from agents import AGENTS, AGENT_MAP
from company_workspace import (
    list_project_files,
    load_memory,
    run_project_command,
    save_memory,
    slugify,
    write_project_file,
)
from orchestrator import DEFAULT_MODEL, chat_completion


def _parse_json_loose(raw: str) -> dict:
    txt = raw.strip()
    if txt.startswith("```"):
        txt = txt.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    try:
        return json.loads(txt)
    except Exception:
        m = re.search(r"\{.*\}", txt, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


def ceo_triage(api_key: str, user_msg: str, mem: dict, model: str) -> dict:
    projects_brief = [
        f"- {slug}: {p.get('title')} [{p.get('status')}]"
        for slug, p in list(mem.get("projects", {}).items())[-8:]
    ]
    roster_text = "\n".join(f"- {a['id']}: {a['name']} ({a['division']})" for a in AGENTS)
    prompt = (
        "You are the AI Company CEO talking to the Founder (Rohit). "
        "Decide whether Rohit's message is:\n"
        '1. "chat" (casual greeting, quick question, or status inquiry you can answer directly)\n'
        '2. "execute" (a project, task, or responsibility to delegate to your company departments)\n\n'
        f"Active Company Projects:\n{chr(10).join(projects_brief) or '(none yet)'}\n\n"
        f"Available Department Heads:\n{roster_text}\n\n"
        "Respond ONLY with valid JSON:\n"
        '{"mode": "chat"|"execute", "reply": "direct reply if chat mode", '
        '"project_slug": "short-kebab-slug", "project_title": "Short Title", '
        '"plan_summary": "1-line CEO plan", '
        '"tasks": [{"agent_id": "...", "title": "...", "instruction": "..."}]}'
    )
    res = chat_completion(
        api_key,
        [{"role": "system", "content": prompt}, {"role": "user", "content": user_msg}],
        model=model,
        temperature=0.2,
        max_tokens=1200,
    )
    return _parse_json_loose(res["content"])


def run_department_task(api_key: str, project_slug: str, goal: str, task: dict, model: str) -> dict:
    agent = AGENT_MAP.get(task.get("agent_id", ""), AGENTS[0])
    t0 = time.time()
    existing_files = list_project_files(project_slug)
    prompt = (
        f"Company Mission: {goal}\n"
        f"Project Workspace: {project_slug}\n"
        f"Existing Files: {existing_files or 'none'}\n\n"
        f"Your Department Task: {task['title']}\n"
        f"Instructions: {task['instruction']}\n\n"
        "You can create real files in the project workspace and optionally run one verification command.\n"
        "Respond ONLY with valid JSON:\n"
        '{"summary": "concise report of what you built/decided", '
        '"files": [{"path": "relative/file.ext", "content": "full file content"}], '
        '"run_command": "optional single shell command to test/verify, or empty string"}'
    )
    res = chat_completion(
        api_key,
        [
            {"role": "system", "content": agent["system_prompt"]},
            {"role": "user", "content": prompt},
        ],
        model=model,
        temperature=0.3,
        max_tokens=1600,
    )
    created_files = []
    cmd_output = ""
    summary = res["content"]

    try:
        data = _parse_json_loose(res["content"])
        summary = data.get("summary") or summary
        for f in data.get("files") or []:
            if isinstance(f, dict) and f.get("path") and "content" in f:
                write_project_file(project_slug, f["path"], str(f["content"]))
                created_files.append(f["path"])
        cmd = (data.get("run_command") or "").strip()
        if cmd:
            cmd_output = run_project_command(project_slug, cmd)
    except Exception:
        pass

    return {
        "agent_id": agent["id"],
        "agent_name": agent["name"],
        "icon": agent["icon"],
        "title": task["title"],
        "summary": summary,
        "created_files": created_files,
        "cmd_output": cmd_output,
        "latency_ms": int((time.time() - t0) * 1000),
    }


def handle_ceo_message(api_key: str, user_msg: str, model: str = DEFAULT_MODEL, progress_cb=None) -> str:
    mem = load_memory()
    triage = ceo_triage(api_key, user_msg, mem, model)

    if triage.get("mode") == "chat":
        mem.setdefault("notes", []).append({"ts": time.strftime("%Y-%m-%d %H:%M"), "msg": user_msg[:160]})
        mem["notes"] = mem["notes"][-20:]
        save_memory(mem)
        return triage.get("reply") or "Ready, Boss. Tell me what you want the company to build or run."

    slug = slugify(triage.get("project_slug") or triage.get("project_title") or "mission")
    title = triage.get("project_title") or slug
    tasks = (triage.get("tasks") or [])[:4]

    if progress_cb:
        team = ", ".join(AGENT_MAP.get(t.get("agent_id", ""), AGENTS[0])["name"] for t in tasks)
        progress_cb(f"🏢 CEO Brief: {title}\nPlan: {triage.get('plan_summary', '')}\nAssigning to: {team}")

    results = []
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(tasks)))) as pool:
        futs = {pool.submit(run_department_task, api_key, slug, user_msg, t, model): i for i, t in enumerate(tasks)}
        ordered = [None] * len(tasks)
        for fut in as_completed(futs):
            ordered[futs[fut]] = fut.result()
        results = [r for r in ordered if r is not None]

    all_files = list_project_files(slug)
    mem.setdefault("projects", {})[slug] = {
        "title": title,
        "status": "active",
        "plan": triage.get("plan_summary", ""),
        "files": all_files,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_memory(mem)

    dept_reports = "\n\n".join(
        f"{r['icon']} {r['agent_name']} ({r['title']}):\n{r['summary']}"
        + (f"\nFiles: {', '.join(r['created_files'])}" if r["created_files"] else "")
        + (f"\nTest Output: {r['cmd_output'][:400]}" if r["cmd_output"] else "")
        for r in results
    )

    synth_prompt = (
        "You are the AI Company CEO reporting back to the Founder (Rohit) on Telegram. "
        "Summarize what each department delivered, which real files were created in the project workspace, "
        "any test results, and clear next steps or decisions needed from him. Be crisp and executive."
    )
    final = chat_completion(
        api_key,
        [
            {"role": "system", "content": synth_prompt},
            {"role": "user", "content": f"Founder Request: {user_msg}\nProject Folder: company_data/projects/{slug}\nAll Workspace Files: {all_files}\n\nDepartment Reports:\n{dept_reports}"},
        ],
        model=model,
        temperature=0.3,
        max_tokens=1200,
    )
    return f"🏢 Project: {title} (company_data/projects/{slug})\n\n{final['content']}"

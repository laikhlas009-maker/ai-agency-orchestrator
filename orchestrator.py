"""Multi-Agent AI Orchestrator powered by Groq."""

import json
import re
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from agents import AGENTS, AGENT_MAP

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
DEFAULT_MODEL = "openai/gpt-oss-20b"
FALLBACK_MODEL = "openai/gpt-oss-120b"


def _parse_retry_wait(body: str, headers, attempt: int) -> float:
    m = re.search(r"try again in ([\d.]+)s", body, re.IGNORECASE)
    if m:
        return min(65.0, float(m.group(1)) + 1.5)
    if headers and headers.get("Retry-After"):
        try:
            return min(65.0, float(headers.get("Retry-After")) + 1.5)
        except ValueError:
            pass
    return min(60.0, 5.0 * (attempt + 1))


def _shrink_payload_for_413(payload: dict, shrink_step: int) -> dict:
    char_limits = [10000, 6000, 3500]
    token_caps = [1536, 1024, 768]
    idx = min(shrink_step, len(char_limits) - 1)
    max_chars = char_limits[idx]
    max_tok = token_caps[idx]

    new_msgs = []
    for m in payload.get("messages", []):
        content = m.get("content", "")
        if isinstance(content, str) and len(content) > max_chars:
            half = max_chars // 2
            content = content[:half] + "\n\n[...truncated for token budget...]\n\n" + content[-half:]
        new_msgs.append({**m, "content": content})

    updated = {**payload, "messages": new_msgs}
    if "max_tokens" in updated:
        updated["max_tokens"] = min(int(updated["max_tokens"]), max_tok)
    return updated


def _groq_request(url: str, api_key: str, payload: dict | None = None, timeout: int = 60) -> dict:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "ai-agency-orchestrator/1.0",
    }
    tried_fallback = False
    shrink_step = 0
    for attempt in range(8):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            if e.code == 413 and payload and shrink_step < 3:
                payload = _shrink_payload_for_413(payload, shrink_step)
                shrink_step += 1
                continue
            if e.code == 429 and attempt < 7:
                if payload and not tried_fallback and payload.get("model") != FALLBACK_MODEL:
                    tried_fallback = True
                    payload = {**payload, "model": FALLBACK_MODEL}
                    continue
                wait_sec = _parse_retry_wait(body, e.headers, attempt)
                time.sleep(wait_sec)
                continue
            raise RuntimeError(f"Groq API error {e.code}: {body}") from e
    raise RuntimeError("Groq API request failed after retries")


def list_models(api_key: str) -> list[str]:
    data = _groq_request(GROQ_MODELS_URL, api_key)
    return sorted(m["id"] for m in data.get("data", []))


def chat_completion(
    api_key: str,
    messages: list[dict],
    model: str = DEFAULT_MODEL,
    temperature: float = 0.4,
    max_tokens: int = 2048,
) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if "gpt-oss" in model:
        payload["reasoning_effort"] = "low"
    res = _groq_request(GROQ_CHAT_URL, api_key, payload)
    choice = (res["choices"][0]["message"].get("content") or "").strip()
    if not choice:
        payload["max_tokens"] = min(max(max_tokens * 2, 2048), 2560)
        res = _groq_request(GROQ_CHAT_URL, api_key, payload)
        choice = (res["choices"][0]["message"].get("content") or "").strip()
    usage = res.get("usage", {})
    return {"content": choice, "usage": usage}


def plan_subtasks(api_key: str, goal: str, model: str = DEFAULT_MODEL, selected_agent_ids: list[str] | None = None) -> dict:
    if selected_agent_ids:
        pool = [AGENT_MAP[aid] for aid in selected_agent_ids if aid in AGENT_MAP]
    else:
        pool = AGENTS

    roster_text = "\n".join(f'- {a["id"]}: {a["name"]} ({a["division"]}) - {a["role"]}' for a in pool)
    planner_prompt = (
        "You are the Agency AI Orchestrator. Break the user's goal into 2 to 4 focused, "
        "non-overlapping subtasks and assign each to the best specialist agent from the roster.\n\n"
        f"Available Agents:\n{roster_text}\n\n"
        "Respond ONLY with valid JSON matching this exact schema (no markdown fences):\n"
        '{"summary": "1-sentence plan overview", "tasks": [{"agent_id": "...", "title": "...", "instruction": "..."}]}'
    )
    res = chat_completion(
        api_key,
        [
            {"role": "system", "content": planner_prompt},
            {"role": "user", "content": goal},
        ],
        model=model,
        temperature=0.2,
        max_tokens=1024,
    )
    raw = res["content"].strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    plan = json.loads(raw)
    return {"plan": plan, "usage": res["usage"]}


def run_specialist(api_key: str, goal: str, task: dict, model: str = DEFAULT_MODEL) -> dict:
    agent = AGENT_MAP.get(task["agent_id"], AGENTS[0])
    t0 = time.time()
    prompt = (
        f"Overall Mission: {goal}\n\n"
        f"Your Assigned Subtask: {task['title']}\n"
        f"Instructions: {task['instruction']}\n\n"
        "Provide a crisp, actionable, high-signal deliverable for your part."
    )
    res = chat_completion(
        api_key,
        [
            {"role": "system", "content": agent["system_prompt"]},
            {"role": "user", "content": prompt},
        ],
        model=model,
        temperature=0.4,
        max_tokens=800,
    )
    return {
        "agent_id": agent["id"],
        "agent_name": agent["name"],
        "division": agent["division"],
        "icon": agent["icon"],
        "color": agent["color"],
        "title": task["title"],
        "instruction": task["instruction"],
        "output": res["content"],
        "usage": res["usage"],
        "latency_ms": int((time.time() - t0) * 1000),
    }


def synthesize_results(api_key: str, goal: str, agent_results: list[dict], model: str = DEFAULT_MODEL) -> dict:
    sections = "\n\n".join(
        f"### {r['agent_name']} ({r['title']})\n{r['output']}" for r in agent_results
    )
    synth_prompt = (
        "You are the Agency AI Orchestrator. Synthesize the specialist reports below into "
        "one cohesive, executive-ready final deliverable that directly accomplishes the user's goal. "
        "Remove redundancy, resolve any conflicts, and present clear next steps."
    )
    res = chat_completion(
        api_key,
        [
            {"role": "system", "content": synth_prompt},
            {"role": "user", "content": f"Goal: {goal}\n\nSpecialist Outputs:\n{sections}"},
        ],
        model=model,
        temperature=0.3,
        max_tokens=1200,
    )
    return {"final_output": res["content"], "usage": res["usage"]}


def orchestrate(
    api_key: str,
    goal: str,
    model: str = DEFAULT_MODEL,
    selected_agent_ids: list[str] | None = None,
) -> dict:
    t_start = time.time()
    planned = plan_subtasks(api_key, goal, model=model, selected_agent_ids=selected_agent_ids)
    plan = planned["plan"]
    tasks = plan.get("tasks", [])[:4]

    agent_results = []
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(tasks)))) as pool:
        futures = {pool.submit(run_specialist, api_key, goal, t, model): i for i, t in enumerate(tasks)}
        ordered = [None] * len(tasks)
        for fut in as_completed(futures):
            idx = futures[fut]
            ordered[idx] = fut.result()
        agent_results = [r for r in ordered if r is not None]

    synth = synthesize_results(api_key, goal, agent_results, model=model)
    total_ms = int((time.time() - t_start) * 1000)

    total_tokens = (
        planned["usage"].get("total_tokens", 0)
        + sum(r["usage"].get("total_tokens", 0) for r in agent_results)
        + synth["usage"].get("total_tokens", 0)
    )

    return {
        "id": f"run_{int(time.time() * 1000)}",
        "goal": goal,
        "model": model,
        "plan_summary": plan.get("summary", ""),
        "agent_results": agent_results,
        "final_output": synth["final_output"],
        "total_tokens": total_tokens,
        "total_ms": total_ms,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


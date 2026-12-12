"""Zero-dependency Telegram Bot for Autonomous AI Company (with Zero-Touch Autopilot)."""

import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from agents import AGENTS, AGENT_MAP
from company_autopilot import AutopilotDaemon
from company_ceo import handle_ceo_message
from company_workspace import list_project_files, load_memory, save_memory
from orchestrator import DEFAULT_MODEL, chat_completion

BASE_DIR = Path(__file__).resolve().parent


def load_dotenv() -> None:
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

BOT_TOKEN = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
GROQ_KEY = (os.environ.get("GROQ_API_KEY") or "").strip()
ALLOWED_USER = (os.environ.get("TELEGRAM_ALLOWED_USER_ID") or "").strip()
CURRENT_MODEL = (os.environ.get("GROQ_MODEL") or DEFAULT_MODEL).strip()
AUTOPILOT_INTERVAL = int((os.environ.get("AUTOPILOT_INTERVAL_MINUTES") or "60").strip())

DAEMON: AutopilotDaemon | None = None


def tg_call(method: str, payload: dict | None = None, timeout: int = 35) -> dict:
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method="POST" if data else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_long_message(chat_id: int, text: str) -> None:
    chunk_size = 3900
    text = text.strip() or "(empty response)"
    for i in range(0, len(text), chunk_size):
        chunk = text[i : i + chunk_size]
        tg_call("sendMessage", {"chat_id": chat_id, "text": chunk})


def _get_founder_chat_id() -> int | None:
    mem = load_memory()
    cid = mem.get("founder_chat_id")
    if cid:
        return int(cid)
    if ALLOWED_USER.isdigit():
        return int(ALLOWED_USER)
    return None


def _autopilot_notify(text: str) -> None:
    cid = _get_founder_chat_id()
    if not cid:
        print("[Autopilot] No founder_chat_id yet; skipping Telegram push.")
        return
    try:
        send_long_message(cid, text)
    except Exception as e:
        print(f"[Autopilot Notify Error] {e}")


def handle_message(chat_id: int, user_id: int, text: str) -> None:
    global CURRENT_MODEL
    if ALLOWED_USER and str(user_id) != ALLOWED_USER:
        send_long_message(chat_id, f"Unauthorized user ID: {user_id}")
        return

    mem = load_memory()
    if mem.get("founder_chat_id") != chat_id:
        mem["founder_chat_id"] = chat_id
        save_memory(mem)

    text = text.strip()
    if not text:
        return

    if text.startswith("/start") or text.startswith("/help"):
        help_msg = (
            "🏢 Autonomous AI Company (Zero-Touch Autopilot + CEO Mode)\n\n"
            "Autopilot is ON by default: the company scans GitHub bounties, invents & builds projects, "
            "runs tests, and pushes updates here automatically.\n\n"
            "You can also message any directive directly, or use:\n"
            "/autopilot [status|on|off|run] - Control or trigger autonomous cycle\n"
            "/projects - List active company projects\n"
            "/files <project_slug> - List files built in a project\n"
            "/agents - List all 12 department heads\n"
            "/ask <agent_id> <message> - Chat 1-on-1 with a department head\n"
            "/model <model_id> - Switch Groq model\n"
            "/myid - Show your Telegram user ID"
        )
        send_long_message(chat_id, help_msg)
        return

    if text.startswith("/autopilot"):
        arg = text.split(maxsplit=1)[1].strip().lower() if len(text.split(maxsplit=1)) > 1 else "status"
        if not DAEMON:
            send_long_message(chat_id, "Autopilot daemon not initialized.")
            return
        if arg == "on":
            DAEMON.enabled = True
            send_long_message(chat_id, "✅ Autopilot enabled.")
        elif arg == "off":
            DAEMON.enabled = False
            send_long_message(chat_id, "⏸️ Autopilot paused.")
        elif arg == "run":
            send_long_message(chat_id, "🚀 Triggering autonomous cycle now...")
            threading.Thread(target=DAEMON.trigger_now, daemon=True).start()
        else:
            ap = load_memory().get("autopilot", {})
            send_long_message(
                chat_id,
                f"🤖 Autopilot: {'ON' if DAEMON.enabled else 'PAUSED'}\n"
                f"Interval: {AUTOPILOT_INTERVAL} min\n"
                f"Cycles completed: {ap.get('cycle_count', 0)}\n"
                f"Last run: {ap.get('last_run') or 'pending'}",
            )
        return

    if text.startswith("/myid"):
        send_long_message(chat_id, f"Your Telegram User ID: {user_id}")
        return

    if text.startswith("/projects"):
        projs = load_memory().get("projects", {})
        if not projs:
            send_long_message(chat_id, "No projects yet. Autopilot will start building shortly!")
            return
        lines = [
            f"📁 {slug} — {p.get('title')} ({len(p.get('files', []))} files, updated {p.get('updated_at')})"
            for slug, p in projs.items()
        ]
        send_long_message(chat_id, "Company Projects:\n\n" + "\n".join(lines))
        return

    if text.startswith("/files"):
        parts = text.split(maxsplit=1)
        if len(parts) < 2:
            send_long_message(chat_id, "Usage: /files <project_slug>")
            return
        files = list_project_files(parts[1].strip())
        send_long_message(chat_id, f"Files in {parts[1].strip()}:\n" + ("\n".join(files) or "(none)"))
        return

    if text.startswith("/agents"):
        lines = [f"{a['icon']} {a['id']} ({a['name']}): {a['role']}" for a in AGENTS]
        send_long_message(chat_id, "Department Heads:\n\n" + "\n".join(lines))
        return

    if text.startswith("/model"):
        parts = text.split(maxsplit=1)
        if len(parts) < 2:
            send_long_message(chat_id, f"Current model: {CURRENT_MODEL}\nUsage: /model openai/gpt-oss-20b")
            return
        CURRENT_MODEL = parts[1].strip()
        if DAEMON:
            DAEMON.model = CURRENT_MODEL
        send_long_message(chat_id, f"Switched model to: {CURRENT_MODEL}")
        return

    if text.startswith("/ask"):
        parts = text.split(maxsplit=2)
        if len(parts) < 3 or parts[1] not in AGENT_MAP:
            send_long_message(chat_id, "Usage: /ask <agent_id> <your question>\nRun /agents to see valid agent_id values.")
            return
        agent = AGENT_MAP[parts[1]]
        tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
        try:
            res = chat_completion(
                GROQ_KEY,
                [
                    {"role": "system", "content": agent["system_prompt"]},
                    {"role": "user", "content": parts[2]},
                ],
                model=CURRENT_MODEL,
            )
            send_long_message(chat_id, f"{agent['icon']} {agent['name']}:\n\n{res['content']}")
        except Exception as e:
            send_long_message(chat_id, f"Error: {e}")
        return

    tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    try:
        reply = handle_ceo_message(
            GROQ_KEY,
            text,
            model=CURRENT_MODEL,
            progress_cb=lambda msg: send_long_message(chat_id, msg),
        )
        send_long_message(chat_id, reply)
    except Exception as e:
        send_long_message(chat_id, f"❌ Company execution error: {e}")


def main() -> None:
    global DAEMON
    if not BOT_TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN in .env")
    if not GROQ_KEY:
        raise SystemExit("Missing GROQ_API_KEY in .env")

    DAEMON = AutopilotDaemon(
        api_key=GROQ_KEY,
        model=CURRENT_MODEL,
        interval_minutes=AUTOPILOT_INTERVAL,
        notify_cb=_autopilot_notify,
    )
    DAEMON.start()
    print(f"Autonomous AI Company Bot + Autopilot running (interval={AUTOPILOT_INTERVAL}m, enabled={DAEMON.enabled})...")

    offset = 0
    while True:
        try:
            res = tg_call("getUpdates", {"offset": offset, "timeout": 25}, timeout=35)
            for upd in res.get("result", []):
                offset = upd["update_id"] + 1
                msg = upd.get("message") or {}
                chat_id = (msg.get("chat") or {}).get("id")
                user_id = (msg.get("from") or {}).get("id")
                text = msg.get("text") or ""
                if chat_id and text:
                    handle_message(chat_id, user_id, text)
        except urllib.error.HTTPError as e:
            print(f"[TG HTTP Error] {e.code}: {e.read().decode('utf-8', errors='replace')}")
            time.sleep(3)
        except Exception as e:
            print(f"[TG Error] {e}")
            time.sleep(3)


if __name__ == "__main__":
    main()

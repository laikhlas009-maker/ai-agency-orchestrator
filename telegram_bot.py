"""Zero-dependency Telegram Bot for AI Agency Orchestrator."""

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from agents import AGENTS, AGENT_MAP
from orchestrator import DEFAULT_MODEL, chat_completion, orchestrate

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


def handle_message(chat_id: int, user_id: int, text: str) -> None:
    global CURRENT_MODEL
    if ALLOWED_USER and str(user_id) != ALLOWED_USER:
        send_long_message(chat_id, f"Unauthorized user ID: {user_id}")
        return

    text = text.strip()
    if not text:
        return

    if text.startswith("/start") or text.startswith("/help"):
        help_msg = (
            "⚡ AI Agency Orchestrator Bot\n\n"
            "Just send any task or mission as a normal message, and the Orchestrator will break it down, "
            "run specialist agents in parallel, and send back the final deliverable.\n\n"
            "Commands:\n"
            "/agents - List all 12 specialist agents\n"
            "/ask <agent_id> <message> - Chat 1-on-1 with one specialist\n"
            "/model <model_id> - Switch Groq model\n"
            "/myid - Show your Telegram user ID"
        )
        send_long_message(chat_id, help_msg)
        return

    if text.startswith("/myid"):
        send_long_message(chat_id, f"Your Telegram User ID: {user_id}")
        return

    if text.startswith("/agents"):
        lines = [f"{a['icon']} {a['id']} ({a['name']}): {a['role']}" for a in AGENTS]
        send_long_message(chat_id, "Specialist Agents:\n\n" + "\n".join(lines))
        return

    if text.startswith("/model"):
        parts = text.split(maxsplit=1)
        if len(parts) < 2:
            send_long_message(chat_id, f"Current model: {CURRENT_MODEL}\nUsage: /model openai/gpt-oss-20b")
            return
        CURRENT_MODEL = parts[1].strip()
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

    tg_call("sendMessage", {"chat_id": chat_id, "text": f"⚡ Mission received! Dispatching specialist agents ({CURRENT_MODEL})..."})
    tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    try:
        res = orchestrate(GROQ_KEY, text, model=CURRENT_MODEL)
        agents_used = ", ".join(f"{r['icon']} {r['agent_name']}" for r in res["agent_results"])
        header = (
            f"✅ Done in {res['total_ms'] / 1000:.1f}s ({res['total_tokens']} tokens)\n"
            f"Team: {agents_used}\n"
            f"Plan: {res['plan_summary']}\n\n"
        )
        send_long_message(chat_id, header + res["final_output"])
    except Exception as e:
        send_long_message(chat_id, f"❌ Orchestration failed: {e}")


def main() -> None:
    if not BOT_TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN in .env")
    if not GROQ_KEY:
        raise SystemExit("Missing GROQ_API_KEY in .env")

    print("Telegram AI Agency Bot is running...")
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

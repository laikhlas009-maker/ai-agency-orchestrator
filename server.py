"""Zero-dependency HTTP server for AI Agency Orchestrator & Web Dashboard."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from agents import AGENTS, AGENT_MAP
from orchestrator import DEFAULT_MODEL, chat_completion, list_models, orchestrate

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
RUN_HISTORY: list[dict] = []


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


class AgencyHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[Agency] {self.address_string()} - {fmt % args}")

    def _send_json(self, code: int, data: dict | list):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _resolve_key(self, body: dict | None = None) -> str:
        header_key = (self.headers.get("X-Groq-Key") or "").strip()
        body_key = ((body or {}).get("api_key") or "").strip()
        env_key = (os.environ.get("GROQ_API_KEY") or "").strip()
        return body_key or header_key or env_key

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Groq-Key")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            return self._send_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")

        if path == "/api/health":
            has_env_key = bool((os.environ.get("GROQ_API_KEY") or "").strip())
            return self._send_json(200, {
                "ok": True,
                "has_server_key": has_env_key,
                "default_model": DEFAULT_MODEL,
                "agent_count": len(AGENTS),
            })

        if path == "/api/agents":
            return self._send_json(200, {"agents": AGENTS})

        if path == "/api/runs":
            return self._send_json(200, {"runs": RUN_HISTORY[:30]})

        if path == "/api/models":
            key = self._resolve_key()
            if not key:
                return self._send_json(200, {
                    "models": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
                })
            try:
                models = [
                    m for m in list_models(key)
                    if not any(x in m for x in ("whisper", "guard", "orpheus"))
                ]
                return self._send_json(200, {"models": models})
            except Exception as e:
                return self._send_json(400, {"error": str(e)})

        return self._send_json(404, {"error": "Not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json()
        except Exception:
            return self._send_json(400, {"error": "Invalid JSON body"})

        key = self._resolve_key(body)
        if not key:
            return self._send_json(401, {"error": "Missing GROQ_API_KEY. Set it in .env or Settings."})

        if path == "/api/orchestrate":
            goal = (body.get("goal") or "").strip()
            if not goal:
                return self._send_json(400, {"error": "Goal is required"})
            model = (body.get("model") or DEFAULT_MODEL).strip()
            selected_agents = body.get("agents") or None
            try:
                result = orchestrate(key, goal, model=model, selected_agent_ids=selected_agents)
                RUN_HISTORY.insert(0, result)
                return self._send_json(200, result)
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        if path == "/api/agent-chat":
            agent_id = (body.get("agent_id") or "").strip()
            message = (body.get("message") or "").strip()
            history = body.get("history") or []
            model = (body.get("model") or DEFAULT_MODEL).strip()
            if agent_id not in AGENT_MAP:
                return self._send_json(404, {"error": "Unknown agent_id"})
            if not message:
                return self._send_json(400, {"error": "Message is required"})
            agent = AGENT_MAP[agent_id]
            messages = [{"role": "system", "content": agent["system_prompt"]}]
            for h in history[-10:]:
                if h.get("role") in ("user", "assistant") and h.get("content"):
                    messages.append({"role": h["role"], "content": h["content"]})
            messages.append({"role": "user", "content": message})
            try:
                res = chat_completion(key, messages, model=model)
                return self._send_json(200, {
                    "agent_id": agent_id,
                    "agent_name": agent["name"],
                    "reply": res["content"],
                    "usage": res["usage"],
                })
            except Exception as e:
                return self._send_json(500, {"error": str(e)})

        return self._send_json(404, {"error": "Not found"})


def main():
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), AgencyHandler)
    print(f"AI Agency Orchestrator running on http://0.0.0.0:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")


if __name__ == "__main__":
    main()

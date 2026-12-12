# AI Agency Orchestrator

Multi-agent AI Orchestrator & Web Dashboard powered by Groq (`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`), inspired by `msitarzewski/agency-agents`.

## Features
- **Zero external dependencies**: Runs on Python 3.10+ standard library.
- **12 Specialist Agents** across Engineering, Design, Product, Marketing, and Trading & Quant.
- **Auto-Orchestration**: Breaks any mission into 2-4 subtasks, dispatches them to specialist agents in parallel, and synthesizes one executive deliverable.
- **1-on-1 Agent Chat**: Chat directly with any specialist agent.
- **Web Dashboard**: Clean dark-mode UI with live run history, model switching, and Markdown export.

## Quick Start

```bash
git clone https://github.com/laikhlas009-maker/ai-agency-orchestrator.git
cd ai-agency-orchestrator
cp .env.example .env
# Add your GROQ_API_KEY in .env (or enter it in the Web UI Settings)
python3 server.py
```

Open `http://localhost:8000` (or `http://<EC2_PUBLIC_IP>:8000`).

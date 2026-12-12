# AI Agency Orchestrator

Multi-agent AI Orchestrator, Web Dashboard & Telegram Bot powered by Groq (`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`), inspired by `msitarzewski/agency-agents`.

## Features
- **Zero external dependencies**: Runs on Python 3.10+ standard library.
- **12 Specialist Agents** across Engineering, Design, Product, Marketing, and Trading & Quant.
- **Auto-Orchestration**: Breaks any mission into 2-4 subtasks, dispatches them to specialist agents in parallel, and synthesizes one executive deliverable.
- **Telegram Bot (`telegram_bot.py`)**: Send any task on Telegram and get the synthesized result back automatically.
- **Web Dashboard (`server.py`)**: Clean dark-mode UI with 1-on-1 agent chat and model switching.

## Quick Start

```bash
git clone https://github.com/laikhlas009-maker/ai-agency-orchestrator.git
cd ai-agency-orchestrator
cp .env.example .env
# Add GROQ_API_KEY (and TELEGRAM_BOT_TOKEN if using Telegram) in .env
python3 server.py        # Web Dashboard on port 8000
python3 telegram_bot.py  # Telegram Bot
```

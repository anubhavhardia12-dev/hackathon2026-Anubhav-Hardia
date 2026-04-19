# ShopWave autonomous support agent (Hackathon 2026)

Python agent that processes all mock tickets concurrently using OpenAI tool calling against mocked ShopWave integrations. Sample catalog files live under `data/` (derived from the official sample dataset; `ORD-1006` is set to `processing` so ticket `TKT-006` matches the cancellation scenario).

## Prerequisites

- Python 3.11+
- An OpenAI API key

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export OPENAI_API_KEY="your-key-here"
```

Optional environment variables:

- `OPENAI_MODEL` (default `gpt-4o-mini`)
- `SHOPWAVE_DATA_DIR` (default `data` relative to this directory)
- `SHOPWAVE_MAX_CONCURRENCY` (default `5`)
- `SHOPWAVE_AUDIT_PATH` (default `audit_log.json`)

## Run

```bash
python main.py
```

This processes every ticket in `data/tickets.json` and writes `audit_log.json` with per-ticket tool traces and assistant text.

## Regenerate architecture PDF

```bash
python build_architecture.py
```

## Repository layout

- `main.py` — single entry command
- `src/shopwave/` — store, tool mocks, OpenAI loop
- `data/` — tickets, orders, customers, products, knowledge base
- `failure_modes.md` — failure scenarios
- `architecture.pdf` — generated diagram page

## Security

Never commit API keys. This project reads keys only from the environment.

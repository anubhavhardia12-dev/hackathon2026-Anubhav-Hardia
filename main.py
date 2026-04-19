import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from openai import AsyncOpenAI

from shopwave.openai_agent import run_ticket
from shopwave.store import Store


async def _run() -> None:
    data_dir = Path(os.environ.get("SHOPWAVE_DATA_DIR", "data")).resolve()
    if not data_dir.is_absolute():
        data_dir = (ROOT / data_dir).resolve()
    audit_path = Path(os.environ.get("SHOPWAVE_AUDIT_PATH", "audit_log.json"))
    if not audit_path.is_absolute():
        audit_path = (ROOT / audit_path).resolve()
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    conc = max(1, int(os.environ.get("SHOPWAVE_MAX_CONCURRENCY", "5")))
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        print("Set OPENAI_API_KEY in your environment.", file=sys.stderr)
        sys.exit(1)
    tickets_path = data_dir / "tickets.json"
    tickets = json.loads(tickets_path.read_text(encoding="utf-8"))
    store = Store(data_dir)
    client = AsyncOpenAI(api_key=key)
    sem = asyncio.Semaphore(conc)

    async def one(t: dict) -> dict:
        async with sem:
            return await run_ticket(client, model, store, t)

    results = await asyncio.gather(*[one(t) for t in tickets])
    audit_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    ok = sum(1 for r in results if r.get("status") == "completed")
    print(json.dumps({"tickets": len(results), "completed": ok, "audit": str(audit_path)}, indent=2))


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()

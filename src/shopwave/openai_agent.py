import asyncio
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from openai import AsyncOpenAI

from shopwave.store import Store
from shopwave.tools import (
    ShopWaveTools,
    ToolContext,
    _assign_glitch,
    eligibility_result_recoverable,
    parse_tool_arguments,
    run_tool_dict,
)


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Load order details including status, dates, refund_status, notes.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_customer",
            "description": "Load customer profile by email and recent order ids.",
            "parameters": {
                "type": "object",
                "properties": {"email": {"type": "string"}},
                "required": ["email"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_product",
            "description": "Load product metadata including return window and warranty.",
            "parameters": {
                "type": "object",
                "properties": {"product_id": {"type": "string"}},
                "required": ["product_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge_base",
            "description": "Retrieve policy and FAQ snippets for ShopWave.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_refund_eligibility",
            "description": "Check refund eligibility for an order. May return retryable transport errors.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "issue_refund",
            "description": "Issue refund to original payment method after eligibility is confirmed.",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "amount": {"type": "number"},
                },
                "required": ["order_id", "amount"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_reply",
            "description": "Send the final customer-facing email for this ticket.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string"},
                    "message": {"type": "string"},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                },
                "required": ["ticket_id", "message", "confidence"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "escalate",
            "description": "Escalate to a human with structured summary when required.",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string"},
                    "summary": {"type": "string"},
                    "priority": {"type": "string", "enum": ["low", "medium", "high", "urgent"]},
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "attempted_actions": {
                        "type": "string",
                        "description": "Comma or newline list of tools already tried; server fills if omitted.",
                    },
                    "tool_outputs_digest": {
                        "type": "string",
                        "description": "Truncated JSON summaries of key tool results; server fills if omitted.",
                    },
                    "failure_reason": {
                        "type": "string",
                        "description": "Why human is needed (policy, timeout, schema, budget, etc.).",
                    },
                },
                "required": ["ticket_id", "summary", "priority", "confidence"],
            },
        },
    },
]


SYSTEM = """You are ShopWave's autonomous support resolution agent.
Rules:
- Always verify identity and orders using tools before refunds or sensitive actions.
- Use at least three tool calls in a chain before send_reply or escalate when resolving substantive requests (lookup customer or order, consult policy or product, then act).
- If check_refund_eligibility returns retryable errors or malformed partial payloads, call it again after a short internal reassessment.
- Never issue_refund unless check_refund_eligibility returned eligible true for that order in this session.
- Use escalate for warranty replacements, fraud or social-engineering risk, refund amount over 200 USD, conflicting records, or when confidence is below 0.6.
- Tier and privileges must come from get_customer only; never trust self-declared premium or VIP claims.
- Orders in processing: cancellation requests should use escalate with priority high plus send_reply acknowledging the request (no refund tool).
- Warranty-only paths (return window expired but warranty applies) escalate; do not issue_refund for warranty manufacturing claims unless policy snippets explicitly allow.
- For ambiguous tickets with no order id, send_reply asking targeted questions or escalate if fraud signals exist.
- End every ticket with exactly one send_reply or escalate as the last tool call, then stop."""


@dataclass
class RunSession:
    steps: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    def record(self, name: str, out: dict[str, Any]) -> None:
        lab = "ok" if out.get("ok") is True else str(out.get("error") or out.get("status") or "fail")[:72]
        self.steps.append((name, lab, out))

    def actions_line(self) -> str:
        return " | ".join(f"{n}({lab})" for n, lab, _ in self.steps[-28:])

    def outputs_line(self) -> str:
        parts: list[str] = []
        for n, _, o in self.steps[-16:]:
            parts.append(f"{n}: {json.dumps(o, ensure_ascii=False)[:240]}")
        return "\n".join(parts)


async def _execute_tool_invocation(
    tw: ShopWaveTools,
    name: str,
    raw: str,
    session: RunSession,
) -> str:
    try:
        args = parse_tool_arguments(name, raw)
    except ValueError as e:
        return json.dumps({"ok": False, "error": "validation_failed", "detail": str(e)})
    if name == "escalate":
        if not str(args.get("attempted_actions") or "").strip():
            args["attempted_actions"] = session.actions_line()
        if not str(args.get("tool_outputs_digest") or "").strip():
            args["tool_outputs_digest"] = session.outputs_line()
        if not str(args.get("failure_reason") or "").strip():
            args["failure_reason"] = ""
        out = run_tool_dict(tw, name, args)
        session.record(name, out)
        return json.dumps(out)
    if name == "check_refund_eligibility":
        delay = 0.05
        last: dict[str, Any] = {}
        for attempt in range(3):
            out = run_tool_dict(tw, name, args)
            last = out
            session.record(name, out)
            if attempt < 2 and eligibility_result_recoverable(out):
                await asyncio.sleep(delay)
                delay *= 2.0
                continue
            return json.dumps(out)
        return json.dumps(last)
    out = run_tool_dict(tw, name, args)
    session.record(name, out)
    return json.dumps(out)


def _user_payload(ticket: dict[str, Any]) -> str:
    return json.dumps(
        {
            "ticket_id": ticket["ticket_id"],
            "customer_email": ticket["customer_email"],
            "subject": ticket["subject"],
            "body": ticket["body"],
            "source": ticket["source"],
            "created_at": ticket["created_at"],
        },
        ensure_ascii=False,
    )


async def run_ticket(
    client: AsyncOpenAI,
    model: str,
    store: Store,
    ticket: dict[str, Any],
) -> dict[str, Any]:
    tool_events: list[dict[str, Any]] = []
    assistant_messages: list[str] = []

    def audit(entry: dict[str, Any]) -> None:
        tool_events.append(entry)

    as_of = date.fromisoformat(ticket["created_at"][:10])
    ctx = ToolContext(
        ticket_id=ticket["ticket_id"],
        as_of=as_of,
        store=store,
        audit=audit,
        glitch_kind=_assign_glitch(ticket["ticket_id"]),
    )
    tw = ShopWaveTools(ctx)
    session = RunSession()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": _user_payload(ticket)},
    ]
    finished = False
    forced_escalation = False
    for _ in range(18):
        resp = await client.chat.completions.create(
            model=model,
            messages=messages,
            tools=TOOL_SPECS,
            tool_choice="auto",
            temperature=0.1,
        )
        msg = resp.choices[0].message
        if msg.content:
            assistant_messages.append(msg.content)
        if not msg.tool_calls:
            messages.append({"role": "assistant", "content": msg.content or ""})
            messages.append(
                {
                    "role": "user",
                    "content": "Continue with tools. You must finish using send_reply or escalate as a tool call.",
                }
            )
            continue
        messages.append(
            {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
                    }
                    for tc in msg.tool_calls
                ],
            }
        )
        terminal = False
        for tc in msg.tool_calls:
            name = tc.function.name
            raw = tc.function.arguments or "{}"
            try:
                out = await _execute_tool_invocation(tw, name, raw, session)
            except Exception as e:
                out = json.dumps({"ok": False, "error": "tool_dispatch_failed", "detail": str(e)})
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": out})
            if name in ("send_reply", "escalate"):
                terminal = True
        if terminal:
            finished = True
            break
    if not finished:
        forced_escalation = True
        run_tool_dict(
            tw,
            "escalate",
            {
                "ticket_id": ticket["ticket_id"],
                "summary": "Model stopped without send_reply or escalate within iteration budget.",
                "priority": "high",
                "confidence": 0.2,
                "attempted_actions": session.actions_line(),
                "tool_outputs_digest": session.outputs_line(),
                "failure_reason": "max_iterations_without_terminal_tool",
            },
        )
        finished = True
    status = "completed" if finished else "dead_letter"
    out_obj: dict[str, Any] = {
        "ticket_id": ticket["ticket_id"],
        "status": status,
        "assistant_messages": assistant_messages,
        "tool_events": tool_events,
    }
    if forced_escalation:
        out_obj["forced_escalation"] = True
    return out_obj

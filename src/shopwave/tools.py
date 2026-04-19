import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable

from shopwave.store import Store


AuditFn = Callable[[dict[str, Any]], None]


@dataclass
class ToolContext:
    ticket_id: str
    as_of: date
    store: Store
    audit: AuditFn
    eligibility_attempts: int = 0
    glitch_kind: str = field(default="")


def _kb_score(query: str, text: str) -> float:
    words = set(re.findall(r"[a-zA-Z]{3,}", query.lower()))
    if not words:
        return 0.0
    tl = text.lower()
    return sum(1 for w in words if w in tl) / len(words)


def _assign_glitch(ticket_id: str) -> str:
    return ["timeout", "malformed", "ok"][hash(ticket_id) % 3]


class ShopWaveTools:
    def __init__(self, ctx: ToolContext) -> None:
        self._ctx = ctx

    def _log(self, name: str, args: dict[str, Any], result: Any, recovery: str | None) -> None:
        self._ctx.audit(
            {
                "ticket_id": self._ctx.ticket_id,
                "tool": name,
                "arguments": args,
                "result": result,
                "recovery": recovery,
                "ts": time.time(),
            }
        )

    def get_order(self, order_id: str) -> dict[str, Any]:
        args = {"order_id": order_id}
        o = self._ctx.store.order(order_id)
        if not o:
            r = {"ok": False, "error": "order_not_found", "order_id": order_id}
            self._log("get_order", args, r, None)
            return r
        r = {"ok": True, "order": o}
        self._log("get_order", args, r, None)
        return r

    def get_customer(self, email: str) -> dict[str, Any]:
        args = {"email": email}
        c = self._ctx.store.customer_by_email(email)
        if not c:
            r = {"ok": False, "error": "customer_not_found", "email": email}
            self._log("get_customer", args, r, None)
            return r
        cid = c["customer_id"]
        orders = self._ctx.store.orders_for_customer_id(cid)
        r = {
            "ok": True,
            "customer": c,
            "recent_orders": [{"order_id": x["order_id"], "status": x["status"], "order_date": x.get("order_date")} for x in orders[:8]],
        }
        self._log("get_customer", args, r, None)
        return r

    def get_product(self, product_id: str) -> dict[str, Any]:
        args = {"product_id": product_id}
        p = self._ctx.store.product(product_id)
        if not p:
            r = {"ok": False, "error": "product_not_found", "product_id": product_id}
            self._log("get_product", args, r, None)
            return r
        r = {"ok": True, "product": p}
        self._log("get_product", args, r, None)
        return r

    def search_knowledge_base(self, query: str) -> dict[str, Any]:
        args = {"query": query}
        parts = [x.strip() for x in self._ctx.store.kb_text().split("\n\n") if len(x.strip()) > 40]
        ranked = sorted(parts, key=lambda p: _kb_score(query, p), reverse=True)[:5]
        r = {"ok": True, "snippets": ranked}
        self._log("search_knowledge_base", args, {"ok": True, "snippet_count": len(ranked)}, None)
        return r

    def _eligibility_payload(self, order_id: str) -> dict[str, Any]:
        o = self._ctx.store.order(order_id)
        if not o:
            return {"ok": False, "eligible": False, "reason": "order_not_found"}
        if o.get("refund_status") == "refunded":
            return {"ok": True, "eligible": False, "reason": "already_refunded", "order_id": order_id}
        pid = o["product_id"]
        p = self._ctx.store.product(pid)
        if not p:
            return {"ok": False, "eligible": False, "reason": "product_missing"}
        cust = self._ctx.store.customer_by_id(o["customer_id"]) or {}
        notes = (o.get("notes") or "").lower()
        dam = "damaged" in notes or "cracked" in notes or ("arrived" in notes and "damaged" in notes)
        wrong = "wrong" in notes and ("delivered" in notes or "colour" in notes or "color" in notes or "received" in notes)
        as_of = self._ctx.as_of
        rd = Store.parse_iso_date(o.get("return_deadline"))
        dd = Store.parse_iso_date(o.get("delivery_date"))
        rw = int(p.get("return_window_days") or 30)
        computed_deadline = rd
        if not computed_deadline and dd:
            computed_deadline = dd + timedelta(days=rw)
        if o.get("status") == "processing":
            return {"ok": True, "eligible": False, "reason": "order_not_delivered_use_cancellation_flow", "order_id": order_id}
        if "warranty still active" in notes and "return window has expired" in notes:
            return {
                "ok": True,
                "eligible": False,
                "reason": "warranty_claim_route",
                "order_id": order_id,
                "details": {"notes": o.get("notes")},
            }
        if computed_deadline and as_of > computed_deadline and not dam and not wrong:
            vip_ex = (cust.get("tier") or "").lower() == "vip" and ("pre-approved" in notes or "exception" in notes)
            if not vip_ex:
                return {
                    "ok": True,
                    "eligible": False,
                    "reason": "return_window_expired",
                    "order_id": order_id,
                    "details": {"return_deadline": str(computed_deadline), "as_of": as_of.isoformat()},
                }
        if "registered online" in notes and "return window expired" in notes:
            return {"ok": True, "eligible": False, "reason": "non_returnable_registered_device", "order_id": order_id}
        if dam or wrong:
            return {"ok": True, "eligible": True, "reason": "damaged_or_wrong_item_policy", "order_id": order_id, "max_amount": o.get("amount")}
        if computed_deadline and as_of <= computed_deadline:
            return {"ok": True, "eligible": True, "reason": "within_return_window", "order_id": order_id, "max_amount": o.get("amount")}
        return {"ok": True, "eligible": False, "reason": "policy_review_required", "order_id": order_id}

    def check_refund_eligibility(self, order_id: str) -> dict[str, Any]:
        args = {"order_id": order_id}
        self._ctx.eligibility_attempts += 1
        attempt = self._ctx.eligibility_attempts
        g = self._ctx.glitch_kind
        if g == "timeout" and attempt == 1:
            r = {"ok": False, "error": "upstream_timeout", "retryable": True}
            self._log("check_refund_eligibility", args, r, "simulated_timeout")
            return r
        if g == "malformed" and attempt == 1:
            r = {"status": "partial", "reason_code": None, "eligible": "unknown"}
            self._log("check_refund_eligibility", args, r, "simulated_malformed_schema")
            return r
        out = self._eligibility_payload(order_id)
        self._log("check_refund_eligibility", args, out, None)
        return out

    def issue_refund(self, order_id: str, amount: float) -> dict[str, Any]:
        args = {"order_id": order_id, "amount": amount}
        el = self._eligibility_payload(order_id)
        if not el.get("ok") or not el.get("eligible"):
            r = {"ok": False, "error": "not_eligible", "eligibility": el}
            self._log("issue_refund", args, r, None)
            return r
        max_amt = float(el.get("max_amount") or 0)
        if amount > max_amt + 0.01:
            r = {"ok": False, "error": "amount_exceeds_order", "max_amount": max_amt}
            self._log("issue_refund", args, r, None)
            return r
        if amount > 200:
            r = {"ok": False, "error": "amount_over_200_requires_human_approval", "max_amount": max_amt}
            self._log("issue_refund", args, r, None)
            return r
        oid = order_id.strip().upper()
        self._ctx.store.mutate_order(oid, {"refund_status": "refunded", "refund_amount": amount})
        r = {"ok": True, "order_id": oid, "refunded": amount}
        self._log("issue_refund", args, r, None)
        return r

    def send_reply(self, ticket_id: str, message: str, confidence: float) -> dict[str, Any]:
        args = {"ticket_id": ticket_id, "message": message, "confidence": confidence}
        r = {"ok": True, "ticket_id": ticket_id, "confidence": confidence}
        self._log("send_reply", args, r, None)
        return r

    def escalate(
        self,
        ticket_id: str,
        summary: str,
        priority: str,
        confidence: float,
        attempted_actions: str = "",
        tool_outputs_digest: str = "",
        failure_reason: str = "",
    ) -> dict[str, Any]:
        args = {
            "ticket_id": ticket_id,
            "summary": summary,
            "priority": priority,
            "confidence": confidence,
            "attempted_actions": attempted_actions,
            "tool_outputs_digest": tool_outputs_digest,
            "failure_reason": failure_reason,
        }
        r = {
            "ok": True,
            "ticket_id": ticket_id,
            "priority": priority,
            "confidence": confidence,
            "attempted_actions": attempted_actions,
            "tool_outputs_digest": tool_outputs_digest,
            "failure_reason": failure_reason,
        }
        self._log("escalate", args, r, None)
        return r


def parse_tool_arguments(name: str, raw: str) -> dict[str, Any]:
    try:
        data: Any = json.loads(raw) if raw and raw.strip() else {}
    except json.JSONDecodeError as e:
        raise ValueError("invalid_tool_json") from e
    if not isinstance(data, dict):
        raise ValueError("tool_args_must_be_object")
    if name == "get_order":
        oid = data.get("order_id")
        if not oid or not isinstance(oid, str) or not oid.strip():
            raise ValueError("order_id_required")
        return {"order_id": oid.strip()}
    if name == "get_customer":
        em = data.get("email")
        if not em or not isinstance(em, str) or "@" not in em:
            raise ValueError("email_required")
        return {"email": em.strip()}
    if name == "get_product":
        pid = data.get("product_id")
        if not pid or not isinstance(pid, str) or not pid.strip():
            raise ValueError("product_id_required")
        return {"product_id": pid.strip()}
    if name == "search_knowledge_base":
        q = data.get("query")
        if not q or not isinstance(q, str) or not q.strip():
            raise ValueError("query_required")
        return {"query": q.strip()}
    if name == "check_refund_eligibility":
        oid = data.get("order_id")
        if not oid or not isinstance(oid, str) or not oid.strip():
            raise ValueError("order_id_required")
        return {"order_id": oid.strip()}
    if name == "issue_refund":
        oid = data.get("order_id")
        amt = data.get("amount")
        if not oid or not isinstance(oid, str) or not oid.strip():
            raise ValueError("order_id_required")
        if amt is None or (isinstance(amt, (int, float)) and amt <= 0):
            raise ValueError("amount_required_positive")
        return {"order_id": oid.strip(), "amount": float(amt)}
    if name == "send_reply":
        tid = data.get("ticket_id")
        msg = data.get("message")
        conf = data.get("confidence")
        if not tid or not isinstance(tid, str) or not tid.strip():
            raise ValueError("ticket_id_required")
        if not msg or not isinstance(msg, str) or not msg.strip():
            raise ValueError("message_required")
        if conf is None or not isinstance(conf, (int, float)) or conf < 0 or conf > 1:
            raise ValueError("confidence_0_1_required")
        return {"ticket_id": tid.strip(), "message": msg.strip(), "confidence": float(conf)}
    if name == "escalate":
        tid = data.get("ticket_id")
        summ = data.get("summary")
        pri = data.get("priority")
        conf = data.get("confidence")
        if not tid or not isinstance(tid, str) or not tid.strip():
            raise ValueError("ticket_id_required")
        if not summ or not isinstance(summ, str) or not summ.strip():
            raise ValueError("summary_required")
        if pri not in ("low", "medium", "high", "urgent"):
            raise ValueError("priority_enum_invalid")
        if conf is None or not isinstance(conf, (int, float)) or conf < 0 or conf > 1:
            raise ValueError("confidence_0_1_required")
        def _ostr(key: str) -> str:
            v = data.get(key)
            return "" if v is None else str(v)

        return {
            "ticket_id": tid.strip(),
            "summary": summ.strip(),
            "priority": pri,
            "confidence": float(conf),
            "attempted_actions": _ostr("attempted_actions"),
            "tool_outputs_digest": _ostr("tool_outputs_digest"),
            "failure_reason": _ostr("failure_reason"),
        }
    raise ValueError("unknown_tool")


def run_tool_dict(tool: ShopWaveTools, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "get_order":
        return tool.get_order(args["order_id"])
    if name == "get_customer":
        return tool.get_customer(args["email"])
    if name == "get_product":
        return tool.get_product(args["product_id"])
    if name == "search_knowledge_base":
        return tool.search_knowledge_base(args["query"])
    if name == "check_refund_eligibility":
        return tool.check_refund_eligibility(args["order_id"])
    if name == "issue_refund":
        return tool.issue_refund(args["order_id"], float(args["amount"]))
    if name == "send_reply":
        return tool.send_reply(args["ticket_id"], args["message"], float(args["confidence"]))
    if name == "escalate":
        return tool.escalate(
            args["ticket_id"],
            args["summary"],
            args["priority"],
            float(args["confidence"]),
            str(args.get("attempted_actions") or ""),
            str(args.get("tool_outputs_digest") or ""),
            str(args.get("failure_reason") or ""),
        )
    return {"ok": False, "error": "unknown_tool", "name": name}


def dispatch(tool: ShopWaveTools, name: str, arguments_json: str) -> str:
    try:
        args = parse_tool_arguments(name, arguments_json)
    except ValueError as e:
        return json.dumps({"ok": False, "error": "validation_failed", "detail": str(e)})
    return json.dumps(run_tool_dict(tool, name, args))


def eligibility_result_recoverable(out: dict[str, Any]) -> bool:
    if out.get("retryable") is True:
        return True
    if out.get("status") == "partial" and out.get("eligible") == "unknown":
        return True
    return False

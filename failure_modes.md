# Failure modes

## 1) Refund eligibility dependency returns a retryable fault

**Scenario:** `check_refund_eligibility` returns `upstream_timeout` or a partial schema that does not include a reliable `eligible` boolean.

**Response:** The agent instructions require calling `check_refund_eligibility` again after reconciling context. The audit log records a `recovery` marker on the first failing attempt and a normal structured payload on the next successful attempt.

## 2) Tool arguments are invalid or a dispatch error occurs

**Scenario:** The model emits malformed JSON for tool arguments, or an unexpected tool name slips through.

**Response:** Dispatch wraps failures and returns a structured JSON error to the model as the tool result so the session can continue. The run only fails if no terminal `send_reply` or `escalate` occurs within the iteration budget (`dead_letter` in `audit_log.json`).

## 3) Refund blocked by policy guardrails in tools

**Scenario:** Refund is not eligible, amount exceeds the order, or the amount is over 200 USD and requires human approval per internal policy.

**Response:** `issue_refund` returns `ok: false` with a specific `error` code. The agent must pivot to `escalate` and/or `send_reply` according to the system policy instead of forcing a refund.

## 4) Shared store under concurrent ticket processing

**Scenario:** Multiple tickets run concurrently and mutate overlapping order state (refund status).

**Response:** Each ticket is processed in isolation with sequential tool calls inside its task; refunds are serialized at the Store mutation level for that process. Conflicting human decisions remain the responsibility of the human queue when escalated.

from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos


def _box(pdf: FPDF, x: float, y: float, w: float, h: float, title: str, body: str) -> None:
    pdf.set_draw_color(45, 55, 72)
    pdf.set_fill_color(241, 245, 249)
    pdf.set_line_width(0.35)
    pdf.rect(x, y, w, h, style="DF")
    pdf.set_xy(x + 1.5, y + 1.2)
    pdf.set_font("Helvetica", "B", 7.6)
    pdf.cell(w - 3, 3.6, title, align="C")
    pdf.set_font("Helvetica", size=6.5)
    pdf.set_xy(x + 1.5, y + 5)
    pdf.multi_cell(w - 3, 2.9, body, align="L")


def _arrow_h(pdf: FPDF, x1: float, x2: float, y: float) -> None:
    pdf.set_draw_color(45, 70, 115)
    pdf.set_line_width(1.05)
    inset = 0.5
    xa = x1 + inset
    xb = x2 - inset
    span = max(xb - xa, 0.8)
    head = min(5.8, max(2.4, span * 0.5))
    hw = min(4.0, max(2.2, head * 0.72))
    tip_x = xb
    stem_end = tip_x - head
    pdf.line(xa, y, stem_end, y)
    pdf.line(stem_end, y - hw, tip_x, y)
    pdf.line(stem_end, y + hw, tip_x, y)


def _section(pdf: FPDF, x: float, y: float, cw: float, title: str, bullets: list[str]) -> float:
    pdf.set_xy(x, y)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(30, 40, 55)
    pdf.multi_cell(cw, 3.6, title, align="L")
    pdf.set_font("Helvetica", size=6.7)
    pdf.set_text_color(35, 45, 60)
    for b in bullets:
        pdf.set_x(x)
        pdf.multi_cell(cw, 3.05, f"- {b}", align="L")
    return pdf.get_y()


def main() -> None:
    root = Path(__file__).resolve().parent
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_margins(11, 8, 11)
    pdf.set_auto_page_break(False)
    pdf.add_page()
    page_w = 210
    mx = 11
    w = page_w - 2 * mx
    gutter = 4.0
    col_w = (w - gutter) / 2
    x_r = mx + col_w + gutter

    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(25, 35, 50)
    pdf.cell(0, 6.5, "ShopWave Autonomous Support Agent", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=7.8)
    pdf.cell(0, 4, "One page: data plane, explicit ReAct, decision layer, tool reliability, escalation payload, audit", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1.5)

    y = pdf.get_y()
    pdf.set_draw_color(55, 85, 130)
    pdf.set_fill_color(225, 235, 250)
    pdf.set_line_width(0.4)
    pdf.rect(mx, y, w, 7.2, style="DF")
    pdf.set_xy(mx + 2, y + 1.1)
    pdf.set_font("Helvetica", "B", 7.4)
    pdf.multi_cell(
        w - 4,
        3.4,
        "Agent loop (explicit ReAct): THINK  >  SELECT TOOL  >  EXECUTE  >  OBSERVE  >  REPEAT until terminal action (send_reply or escalate)",
        align="C",
    )
    pdf.set_y(y + 8.5)

    pdf.set_font("Helvetica", "B", 7.8)
    pdf.set_text_color(30, 40, 55)
    pdf.cell(0, 3.5, "End-to-end flow (concurrent tickets)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(0.5)

    d_y = pdf.get_y()
    d_h = 10.5
    sp = 7.5
    n = 6
    gaps = n - 1
    d_w = (w - gaps * sp) / n
    row_w = n * d_w + gaps * sp
    d_mx = mx + (w - row_w) / 2
    labels = [
        ("Data", "tickets + catalog + KB"),
        ("Run", "async gather + sem"),
        ("Model", "chat + tools"),
        ("Tools", "ShopWave mocks"),
        ("Store", "JSON + RAM"),
        ("Out", "audit + reply"),
    ]
    xs = [d_mx + i * (d_w + sp) for i in range(len(labels))]
    for i, (t, b) in enumerate(labels):
        _box(pdf, xs[i], d_y, d_w, d_h, t, b)
    ay = d_y + d_h / 2
    for i in range(len(labels) - 1):
        _arrow_h(pdf, xs[i] + d_w, xs[i + 1], ay)

    y_row = d_y + d_h + 3.5

    pdf.set_font("Helvetica", "B", 7.8)
    pdf.set_xy(mx, y_row)
    pdf.cell(0, 3.5, "Decision engine (self-awareness)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    y_row = pdf.get_y() + 0.5
    y_l = _section(
        pdf,
        mx,
        y_row,
        col_w,
        "Policy + confidence",
        [
            "Terminal tools send_reply and escalate require confidence in 0..1 (schema enforced).",
            "System policy: escalate when confidence < 0.6, refund > USD 200, warranty replacement path, fraud or tier mismatch.",
            "issue_refund only after check_refund_eligibility returned eligible for that order in-session.",
            "Tier and privileges must come from get_customer; never trust self-declared VIP/premium.",
        ],
    )
    y_rr = _section(
        pdf,
        x_r,
        y_row,
        col_w,
        "Escalation payload (structured handoff)",
        [
            "summary: issue + facts verified in tools.",
            "attempted_actions: what the agent already tried (visible in tool_events order).",
            "tool_outputs: key results or errors that justify human takeover.",
            "failure_reason: timeout, malformed schema, policy conflict, or iteration budget.",
            "priority: low | medium | high | urgent plus confidence on the escalate call.",
        ],
    )
    y_row = max(y_l, y_rr) + 3.0

    pdf.set_font("Helvetica", "B", 7.8)
    pdf.set_xy(mx, y_row)
    pdf.cell(0, 3.5, "Tool reliability + audit", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    y_row = pdf.get_y() + 0.5
    y_l2 = _section(
        pdf,
        mx,
        y_row,
        col_w,
        "Tool reliability layer",
        [
            "Max 2 retries per tool on recoverable errors (e.g. retryable timeout / bad payload).",
            "Exponential backoff between re-invocations of the same tool where the model retries.",
            "Validate tool JSON before dispatch; return structured error payload to the model on bad args.",
            "After repeated failure or ambiguous policy: escalate with failure_reason instead of guessing.",
        ],
    )
    y_r2 = _section(
        pdf,
        x_r,
        y_row,
        col_w,
        "Audit log (per ticket)",
        [
            "Reasoning: assistant_messages between tool rounds when the model emits text.",
            "Tool calls: name, arguments, structured results, recovery markers (simulated timeout / malformed schema).",
            "Final decision: terminal tool name plus customer message or escalation summary.",
            "Confidence: value on send_reply / escalate arguments; ties to decision engine rules.",
        ],
    )
    y_row = max(y_l2, y_r2) + 2.5

    pdf.set_font("Helvetica", size=6.6)
    pdf.set_text_color(45, 55, 70)
    pdf.set_xy(mx, y_row)
    pdf.multi_cell(
        w,
        3.0,
        "Runtime: python main.py (OPENAI_API_KEY via env only). Concurrency: SHOPWAVE_MAX_CONCURRENCY. Output: audit_log.json for all 20 tickets. Dead-letter if no terminal tool within max iterations.",
        align="L",
    )

    out = root / "architecture.pdf"
    pdf.output(str(out))
    print(out)


if __name__ == "__main__":
    main()

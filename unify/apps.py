"""
Step 5: generate a small app from a plain-English request.

The request becomes an "app spec": which data to look at, which filters,
which columns, and what action to offer on each row. The spec is checked
against a whitelist and compiled into a parameterised SQL query, so neither
a user nor an LLM can run arbitrary SQL. That guardrail matters more than
the cleverness of the generator.
"""

import json
import re
from dataclasses import dataclass, field

from . import llm

SOURCES = {
    "customer_summary": ["customer_id", "name", "contact_name", "email", "city", "orders", "total_kg",
                         "open_orders", "unpaid_eur", "overdue_eur", "urgent_emails", "last_contact"],
    "orders": ["order_id", "customer_raw", "customer_id", "product", "qty_kg", "order_date", "status"],
    "invoices": ["invoice_id", "bill_to_raw", "customer_id", "amount_eur", "issued", "due", "paid",
                 "days_overdue", "payment_claimed"],
    "emails": ["file", "date", "sender_name", "sender_email", "subject", "customer_id", "intent", "urgent",
               "suggested_action"],
}
OPS = {"=": "=", "!=": "!=", ">": ">", ">=": ">=", "<": "<", "<=": "<=", "in": "IN", "is_null": "IS NULL"}
ACTIONS = {"chase_payment", "apology", "confirm_order", "send_price_list", "account_review", "reconcile", None}


@dataclass
class AppSpec:
    title: str
    source: str
    filters: list = field(default_factory=list)
    columns: list = field(default_factory=list)
    sort: dict | None = None
    action: str | None = None
    explanation: str = ""

    def to_dict(self):
        return {k: v for k, v in self.__dict__.items()}


class SpecError(ValueError):
    pass


def validate(spec):
    if spec.source not in SOURCES:
        raise SpecError(f"unknown source {spec.source!r}")
    allowed = SOURCES[spec.source]
    for f in spec.filters:
        if f.get("field") not in allowed:
            raise SpecError(f"field {f.get('field')!r} not allowed on {spec.source}")
        if f.get("op") not in OPS:
            raise SpecError(f"operator {f.get('op')!r} not allowed")
    for c in spec.columns:
        if c not in allowed:
            raise SpecError(f"column {c!r} not allowed on {spec.source}")
    if spec.sort and spec.sort.get("field") not in allowed:
        raise SpecError("sort field not allowed")
    if spec.action not in ACTIONS:
        raise SpecError(f"unknown action {spec.action!r}")
    return spec


def compile_sql(spec):
    """Turn a validated spec into SQL with every value passed as a parameter."""
    validate(spec)
    cols = ", ".join(spec.columns) if spec.columns else "*"
    where, params = [], []
    for f in spec.filters:
        op = OPS[f["op"]]
        if f["op"] == "is_null":
            where.append(f"{f['field']} IS NULL")
        elif f["op"] == "in":
            vals = list(f["value"])
            where.append(f"{f['field']} IN ({','.join('?' * len(vals))})")
            params += vals
        else:
            where.append(f"{f['field']} {op} ?")
            params.append(f["value"])
    sql = f"SELECT {cols} FROM {spec.source}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if spec.sort:
        sql += f" ORDER BY {spec.sort['field']} {'DESC' if spec.sort.get('desc') else 'ASC'}"
    return sql, params


# Ready-made specs the offline generator picks from, matched on keywords
TEMPLATES = [
    (["overdue", "chase", "owe", "late pay", "unpaid", "debt"],
     AppSpec("Overdue invoices to chase", "invoices",
             [{"field": "paid", "op": "=", "value": "no"}, {"field": "days_overdue", "op": ">", "value": 0}],
             ["invoice_id", "bill_to_raw", "amount_eur", "due", "days_overdue", "payment_claimed"],
             {"field": "days_overdue", "desc": True}, "chase_payment",
             "Unpaid invoices past their due date, oldest first.")),
    (["unhappy", "complain", "angry", "upset", "late deliver", "problem", "issue"],
     AppSpec("Unhappy customers to call today", "emails",
             [{"field": "intent", "op": "in", "value": ["complaint", "late_delivery"]}],
             ["date", "sender_name", "subject", "intent", "suggested_action"],
             {"field": "date", "desc": True}, "apology",
             "Emails that are complaints or chasing late deliveries.")),
    (["ship", "dispatch", "processing", "to send", "pack"],
     AppSpec("Orders to ship", "orders", [{"field": "status", "op": "=", "value": "processing"}],
             ["order_id", "customer_raw", "product", "qty_kg", "order_date"],
             {"field": "order_date", "desc": False}, "confirm_order",
             "Orders that haven't left the roastery yet, oldest first.")),
    (["lead", "new customer", "prospect", "enquir", "wholesale", "unknown"],
     AppSpec("New leads from the inbox", "emails", [{"field": "customer_id", "op": "is_null"}],
             ["date", "sender_name", "sender_email", "subject"], None, "send_price_list",
             "People who emailed but aren't customers yet.")),
    (["risk", "at risk", "churn", "losing", "review"],
     AppSpec("Accounts at risk", "customer_summary",
             [{"field": "urgent_emails", "op": ">", "value": 0}],
             ["name", "contact_name", "urgent_emails", "open_orders", "unpaid_eur", "last_contact"],
             {"field": "urgent_emails", "desc": True}, "account_review",
             "Customers with complaints or late-delivery emails, plus what they owe.")),
    (["reconcile", "paid but", "claimed", "bank transfer", "payment check"],
     AppSpec("Payments to reconcile", "invoices", [{"field": "payment_claimed", "op": "=", "value": 1}],
             ["invoice_id", "bill_to_raw", "amount_eur", "due", "paid"], None, "reconcile",
             "Customer says they've paid, but the ledger still shows unpaid.")),
    (["biggest", "top", "best customer", "volume", "most"],
     AppSpec("Top customers by volume", "customer_summary", [],
             ["name", "city", "orders", "total_kg", "unpaid_eur"], {"field": "total_kg", "desc": True}, None,
             "Customers ranked by kilos ordered.")),
]


def from_keywords(request):
    r = request.lower()
    best, score = None, 0
    for words, spec in TEMPLATES:
        s = sum(1 for w in words if w in r)
        if s > score:
            best, score = spec, s
    return best


def from_llm(request):
    prompt = (
        "You turn a business user's request into a JSON app spec. Allowed sources and fields:\n"
        f"{json.dumps(SOURCES)}\nOperators: {list(OPS)}. Actions: {[a for a in ACTIONS if a]} or null.\n"
        'Reply with only JSON: {"title":..., "source":..., "filters":[{"field":...,"op":...,"value":...}], '
        '"columns":[...], "sort":{"field":...,"desc":true}, "action":..., "explanation":...}\n\n'
        f"Request: {request}")
    raw = json.loads(llm.complete(prompt, json_mode=True))
    return validate(AppSpec(**{k: raw.get(k) for k in AppSpec.__dataclass_fields__ if k in raw}))


def generate(request):
    """Returns (spec, how). Tries the LLM if configured, always validated, else keyword templates."""
    if llm.available():
        try:
            return from_llm(request), "generated by LLM, validated against the schema"
        except Exception as e:
            fallback_note = f"LLM spec rejected ({type(e).__name__}), used template"
    else:
        fallback_note = "matched a template (no LLM configured)"
    spec = from_keywords(request)
    if spec is None:
        raise SpecError("Couldn't map that request yet. Try: overdue invoices, unhappy customers, "
                        "orders to ship, new leads, accounts at risk, payments to reconcile, top customers.")
    return spec, fallback_note


def draft(action, row):
    """Draft a follow-up email for one row of a generated app."""
    who = row.get("contact_name") or row.get("sender_name") or row.get("bill_to_raw") or row.get("customer_raw") or "there"
    first = str(who).split()[0]
    if action == "chase_payment":
        return (f"Hi {first},\n\nA quick reminder that invoice {row.get('invoice_id')} for EUR {row.get('amount_eur'):.2f} "
                f"was due on {row.get('due')}. Could you let me know when we can expect payment?\n\nThanks!")
    if action == "apology":
        return (f"Hi {first},\n\nI'm really sorry about this. I'm looking into it right now and will come back to you "
                f"today with a fix. Thanks for your patience.")
    if action == "confirm_order":
        return (f"Hi,\n\nOrder {row.get('order_id')} ({row.get('qty_kg')}kg {row.get('product')}) is being roasted and "
                f"will ship shortly. We'll send tracking as soon as it's out.")
    if action == "send_price_list":
        return (f"Hi {first},\n\nThanks for getting in touch! I've attached our wholesale price list. Would you like "
                f"to book a quick tasting call?")
    if action == "account_review":
        return (f"Hi {first},\n\nI wanted to check in personally. I know the last few weeks haven't been smooth, and "
                f"I'd love 10 minutes to make sure we get things right for you.")
    if action == "reconcile":
        return f"Internal: check the bank for payment of {row.get('invoice_id')} (EUR {row.get('amount_eur'):.2f})."
    return ""

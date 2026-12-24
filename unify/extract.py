"""
Step 3: turn free-text emails into structured events.

Rules handle the common cases with no API key and no cost. If an LLM is
configured (any OpenAI-compatible server, including a local Ollama), it's
tried first, and its answer is only accepted if it passes validation.
Otherwise we fall back to the rules. The system never depends on the LLM
being right.
"""

import json
import re

from . import llm

INTENTS = ["complaint", "late_delivery", "order_change", "new_order", "payment_sent",
           "new_lead", "question", "thanks"]

RULES = [
    ("late_delivery", r"\b(where is|still (nothing|don't have|not arrived)|meant to arrive|hasn't arrived)\b"),
    ("complaint", r"\b(not happy|burnt|damaged|wrong beans|wrong|frustrating|not ideal|sort this out)\b"),
    ("payment_sent", r"\b(paid|bank transfer|payment sent)\b"),
    ("order_change", r"\b(increase|decrease|change to order|swap|amend)\b"),
    ("new_order", r"\b(place a new order|new order|would like to order)\b"),
    ("new_lead", r"\b(wholesale|price list|stock your|opening a new)\b"),
    ("thanks", r"\b(thanks!|been a hit|happy christmas|just wanted to say)\b"),
    ("question", r"\?"),
]

ACTIONS = {
    "late_delivery": "Check courier tracking and reply with a delivery date today",
    "complaint": "Apologise, offer a replacement or credit, and flag to the roastery",
    "payment_sent": "Mark the invoice as paid once the bank transfer clears",
    "order_change": "Update the order before it ships and confirm by email",
    "new_order": "Create the order and send a price confirmation",
    "new_lead": "Send the wholesale price list and book a tasting call",
    "question": "Reply with a product recommendation",
    "thanks": "Say thanks; good moment to ask for a review",
}

URGENT = {"late_delivery", "complaint"}


def rule_intent(text):
    t = text.lower()
    hits = [name for name, pat in RULES if re.search(pat, t)]
    # A late delivery that's also frustrating is still mainly a late delivery
    return hits[0] if hits else "question", hits


def refs(text):
    return {
        "orders": sorted(set(re.findall(r"ORD-\d{4}", text))),
        "invoices": sorted(set(re.findall(r"INV-\d{4}", text))),
        "amounts": [float(a) for a in re.findall(r"(?:EUR|€)\s?(\d+(?:\.\d+)?)", text)],
    }


def validate(obj):
    return isinstance(obj, dict) and obj.get("intent") in INTENTS


def extract(email, use_llm=True):
    text = f"{email.subject}\n{email.body}"
    found = refs(text)
    method = "rules"
    intent, _ = rule_intent(text)

    if use_llm and llm.available():
        prompt = (f"Classify this customer email for a coffee wholesaler. Reply with only JSON like "
                  f'{{"intent": one of {INTENTS}}}.\n\nSubject: {email.subject}\n\n{email.body}')
        try:
            out = json.loads(llm.complete(prompt, json_mode=True))
            if validate(out):
                intent, method = out["intent"], "llm (validated)"
        except Exception:
            method = "rules (llm answer rejected)"

    return {
        "intent": intent,
        "urgent": intent in URGENT,
        "orders": found["orders"],
        "invoices": found["invoices"],
        "amounts": found["amounts"],
        "suggested_action": ACTIONS[intent],
        "method": method,
    }

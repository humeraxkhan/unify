"""
Step 2: work out which customer each record belongs to.

The same customer shows up as "The Bean Bar Ltd", "Bean Bar", "BEAN BAR LTD"
and "the bean bar" across different files. People can see these are the
same; a computer can't, unless we normalise the names and compare them.

Every match records HOW it was made and how confident we are, so a person
can check the decision instead of trusting a black box.
"""

import re
import unicodedata
from difflib import SequenceMatcher

# Words that don't help tell companies apart
NOISE = {"the", "ltd", "limited", "co", "company", "group", "and", "sons", "inc", "plc", "cafe"}
# Common abbreviations people use in spreadsheets
ABBREV = {"sq": "square", "hotels": "hotel"}


def normalise(name):
    """'Hatch & Sons Café' -> 'hatch'; 'Two Fifty Sq.' -> 'two fifty square'."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    words = re.findall(r"[a-z0-9]+", s)
    words = [ABBREV.get(w, w) for w in words]
    kept = [w for w in words if w not in NOISE]
    return " ".join(kept) or " ".join(words)


def similarity(a, b):
    return SequenceMatcher(None, normalise(a), normalise(b)).ratio()


class Resolver:
    def __init__(self, customers, threshold=0.82):
        self.customers = customers
        self.threshold = threshold
        self.by_norm = {normalise(c["name"]): c for c in customers}
        self.by_email = {c["email"].lower(): c for c in customers}
        self.by_domain = {c["email"].split("@")[1].lower(): c for c in customers}

    def by_name(self, raw):
        """Return (customer or None, method, confidence)."""
        norm = normalise(raw)
        if norm in self.by_norm:
            return self.by_norm[norm], "exact name after cleaning", 1.0
        best, score = None, 0.0
        for c in self.customers:
            s = similarity(raw, c["name"])
            if s > score:
                best, score = c, s
        if score >= self.threshold:
            return best, "fuzzy name match", round(score, 2)
        return None, "no confident match", round(score, 2)

    def by_sender(self, email_addr):
        addr = email_addr.lower()
        if addr in self.by_email:
            return self.by_email[addr], "exact email address", 1.0
        domain = addr.split("@")[-1]
        if domain in self.by_domain:
            return self.by_domain[domain], "same email domain", 0.9
        return None, "unknown sender (possible new lead)", 0.0

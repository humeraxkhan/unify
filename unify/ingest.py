"""
Step 1: read every source as it is. No cleaning yet, because in real life
the data arrives messy and the whole point is to cope with that.
"""

import csv
import os
import re
from dataclasses import dataclass


@dataclass
class Email:
    file: str
    sender_name: str
    sender_email: str
    date: str
    subject: str
    body: str


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def parse_email(path):
    """Very small email parser: headers until the first blank line, then the body."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    head, _, body = text.partition("\n\n")
    headers = {}
    for line in head.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    m = re.match(r"(.*?)\s*<([^>]+)>", headers.get("from", ""))
    name, addr = (m.group(1), m.group(2)) if m else ("", headers.get("from", ""))
    return Email(os.path.basename(path), name.strip(), addr.lower(), headers.get("date", ""),
                 headers.get("subject", ""), body.strip())


def load_sources(folder):
    inbox = os.path.join(folder, "inbox")
    emails = [parse_email(os.path.join(inbox, f)) for f in sorted(os.listdir(inbox)) if f.endswith(".txt")]
    return {
        "customers": read_csv(os.path.join(folder, "customers.csv")),
        "orders": read_csv(os.path.join(folder, "orders.csv")),
        "invoices": read_csv(os.path.join(folder, "invoices.csv")),
        "emails": emails,
    }

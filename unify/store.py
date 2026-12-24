"""
Step 4: put everything into one small database, linked by customer.

Once orders, invoices and emails all point at the same customer_id, questions
that used to mean opening three files become one query. That's the "single
view of the business" this whole demo is about.
"""

import json
import sqlite3
from datetime import date

from .extract import extract
from .resolve import Resolver

SCHEMA = """
CREATE TABLE customers (customer_id TEXT PRIMARY KEY, name TEXT, contact_name TEXT, email TEXT, city TEXT);
CREATE TABLE orders (order_id TEXT PRIMARY KEY, customer_raw TEXT, customer_id TEXT, product TEXT,
                     qty_kg REAL, order_date TEXT, status TEXT, match_method TEXT, match_conf REAL);
CREATE TABLE invoices (invoice_id TEXT PRIMARY KEY, bill_to_raw TEXT, customer_id TEXT, amount_eur REAL,
                       issued TEXT, due TEXT, paid TEXT, days_overdue INTEGER, payment_claimed INTEGER DEFAULT 0,
                       match_method TEXT, match_conf REAL);
CREATE TABLE emails (file TEXT PRIMARY KEY, date TEXT, sender_name TEXT, sender_email TEXT, subject TEXT,
                     body TEXT, customer_id TEXT, intent TEXT, urgent INTEGER, order_refs TEXT,
                     invoice_refs TEXT, suggested_action TEXT, extract_method TEXT, match_method TEXT,
                     match_conf REAL);
CREATE TABLE match_log (source TEXT, record TEXT, raw_value TEXT, customer_id TEXT, method TEXT, confidence REAL);
"""

# One row per customer with everything a person would want at a glance
SUMMARY_VIEW = """
CREATE VIEW customer_summary AS
SELECT c.customer_id, c.name, c.contact_name, c.email, c.city,
  (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.customer_id) AS orders,
  (SELECT COALESCE(SUM(qty_kg),0) FROM orders o WHERE o.customer_id = c.customer_id) AS total_kg,
  (SELECT COUNT(*) FROM orders o WHERE o.customer_id = c.customer_id AND o.status != 'delivered') AS open_orders,
  (SELECT COALESCE(SUM(amount_eur),0) FROM invoices i WHERE i.customer_id = c.customer_id AND i.paid = 'no') AS unpaid_eur,
  (SELECT COALESCE(SUM(amount_eur),0) FROM invoices i WHERE i.customer_id = c.customer_id AND i.paid = 'no' AND i.days_overdue > 0) AS overdue_eur,
  (SELECT COUNT(*) FROM emails e WHERE e.customer_id = c.customer_id AND e.urgent = 1) AS urgent_emails,
  (SELECT MAX(date) FROM emails e WHERE e.customer_id = c.customer_id) AS last_contact
FROM customers c;
"""


def days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def build(sources, as_of="2026-12-23", use_llm=True):
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA + SUMMARY_VIEW)
    res = Resolver(sources["customers"])
    log = lambda *row: db.execute("INSERT INTO match_log VALUES (?,?,?,?,?,?)", row)

    for c in sources["customers"]:
        db.execute("INSERT INTO customers VALUES (?,?,?,?,?)",
                   (c["customer_id"], c["name"], c["contact_name"], c["email"], c["city"]))

    for o in sources["orders"]:
        cust, how, conf = res.by_name(o["customer"])
        cid = cust["customer_id"] if cust else None
        db.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?)",
                   (o["order_id"], o["customer"], cid, o["product"], float(o["qty_kg"]),
                    o["order_date"], o["status"], how, conf))
        log("orders.csv", o["order_id"], o["customer"], cid, how, conf)

    for i in sources["invoices"]:
        cust, how, conf = res.by_name(i["bill_to"])
        cid = cust["customer_id"] if cust else None
        overdue = max(0, days_between(i["due"], as_of)) if i["paid"] == "no" else 0
        db.execute("INSERT INTO invoices (invoice_id, bill_to_raw, customer_id, amount_eur, issued, due, paid,"
                   " days_overdue, match_method, match_conf) VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (i["invoice_id"], i["bill_to"], cid, float(i["amount_eur"]), i["issued"], i["due"],
                    i["paid"], overdue, how, conf))
        log("invoices.csv", i["invoice_id"], i["bill_to"], cid, how, conf)

    for e in sources["emails"]:
        cust, how, conf = res.by_sender(e.sender_email)
        cid = cust["customer_id"] if cust else None
        x = extract(e, use_llm=use_llm)
        db.execute("INSERT INTO emails VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (e.file, e.date, e.sender_name, e.sender_email, e.subject, e.body, cid, x["intent"],
                    int(x["urgent"]), json.dumps(x["orders"]), json.dumps(x["invoices"]),
                    x["suggested_action"], x["method"], how, conf))
        log("inbox", e.file, e.sender_email, cid, how, conf)
        # Cross-source check: a customer says they paid, but the ledger still says unpaid
        if x["intent"] == "payment_sent":
            for inv in x["invoices"]:
                db.execute("UPDATE invoices SET payment_claimed = 1 WHERE invoice_id = ? AND paid = 'no'", (inv,))

    db.commit()
    return db


def rows(db, sql, params=()):
    return [dict(r) for r in db.execute(sql, params).fetchall()]

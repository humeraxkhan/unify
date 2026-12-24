import os
import pytest

from unify.apps import AppSpec, SpecError, compile_sql, generate
from unify.extract import rule_intent, refs
from unify.ingest import load_sources
from unify.resolve import Resolver, normalise
from unify.store import build, rows

DATA = os.path.join(os.path.dirname(__file__), "..", "data", "sample")


@pytest.fixture(scope="module")
def db():
    return build(load_sources(DATA), use_llm=False)


def test_normalise_handles_messy_names():
    assert normalise("The Bean Bar Ltd") == normalise("BEAN BAR LTD") == normalise("the bean bar")
    assert normalise("Hatch & Sons Café") == normalise("Hatch and Sons")
    assert normalise("Two Fifty Sq.") == normalise("Two Fifty Square")


def test_fuzzy_match_catches_typos_but_not_strangers():
    res = Resolver(load_sources(DATA)["customers"])
    cust, how, conf = res.by_name("Northside Bakry Ltd")
    assert cust["customer_id"] == "C005" and how == "fuzzy name match"
    cust, how, _ = res.by_name("Greenleaf Cafe")
    assert cust is None


def test_unknown_sender_is_flagged_as_lead():
    res = Resolver(load_sources(DATA)["customers"])
    cust, how, _ = res.by_sender("mark@greenleafcafe.ie")
    assert cust is None and "lead" in how


def test_intent_and_reference_extraction():
    assert rule_intent("Where is ORD-1036? still nothing")[0] == "late_delivery"
    assert rule_intent("we've paid INV-2202 by bank transfer")[0] == "payment_sent"
    assert refs("ORD-1036 and INV-2202, EUR 312")["amounts"] == [312.0]


def test_every_known_record_is_linked(db):
    unlinked = rows(db, "SELECT record FROM match_log WHERE customer_id IS NULL")
    assert [r["record"] for r in unlinked] == ["08.txt"]  # the genuine new lead


def test_cross_source_payment_claim(db):
    r = rows(db, "SELECT payment_claimed FROM invoices WHERE invoice_id = 'INV-2202'")[0]
    assert r["payment_claimed"] == 1


def test_generated_apps_return_expected_rows(db):
    spec, _ = generate("who owes us money?")
    sql, params = compile_sql(spec)
    ids = [r["invoice_id"] for r in rows(db, sql, params)]
    assert ids == ["INV-2202", "INV-2204", "INV-2205"]


def test_spec_guardrail_blocks_unsafe_fields():
    bad = AppSpec("x", "invoices", [{"field": "paid; DROP TABLE invoices", "op": "=", "value": 1}])
    with pytest.raises(SpecError):
        compile_sql(bad)
    with pytest.raises(SpecError):
        compile_sql(AppSpec("x", "sqlite_master"))


def test_values_are_parameterised_never_inlined():
    spec = AppSpec("x", "orders", [{"field": "status", "op": "=", "value": "x' OR '1'='1"}])
    sql, params = compile_sql(spec)
    assert "OR '1'='1" not in sql and params == ["x' OR '1'='1"]

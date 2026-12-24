"""
Unify demo app.

Run:   pip install -r requirements.txt
       python app.py
Open:  http://127.0.0.1:8050

Optional: point it at an LLM (e.g. a local Ollama) before starting:
       set UNIFY_LLM_BASE_URL=http://localhost:11434/v1
       set UNIFY_LLM_MODEL=llama3.2:3b
"""

import json
import os

from dash import Dash, Input, Output, State, ctx, dash_table, dcc, html

from unify import llm
from unify.apps import SpecError, compile_sql, draft, generate
from unify.ingest import load_sources
from unify.store import build, rows

DATA = os.path.join(os.path.dirname(__file__), "data", "sample")
AS_OF = "2026-12-23"

sources = load_sources(DATA)
db = build(sources, as_of=AS_OF)

INTENT_LABEL = {"late_delivery": "Late delivery", "complaint": "Complaint", "payment_sent": "Says they paid",
                "order_change": "Order change", "new_order": "New order", "new_lead": "New lead",
                "question": "Question", "thanks": "Thanks"}
EXAMPLES = ["Who owes us money?", "Show me unhappy customers", "Which orders still need to ship?",
            "Any new leads in the inbox?", "Which accounts are at risk?", "Payments to reconcile"]


LABELS = {"bill_to_raw": "billed to (as written)", "customer_raw": "customer (as written)",
          "amount_eur": "amount €", "qty_kg": "kg", "payment_claimed": "customer says paid",
          "urgent_emails": "urgent emails", "unpaid_eur": "unpaid €", "overdue_eur": "overdue €"}


def table(data, id_=None, page_size=8, selectable=False):
    cols = [{"name": LABELS.get(c, c.replace("_", " ")), "id": c} for c in (data[0].keys() if data else [])]
    kw = {"id": id_} if id_ else {}
    return dash_table.DataTable(
        data=data, columns=cols, page_size=page_size, row_selectable="single" if selectable else False,
        style_cell={"fontFamily": "-apple-system, Segoe UI, Roboto, Arial, sans-serif", "fontSize": "13px",
                    "textAlign": "left", "padding": "6px", "whiteSpace": "normal", "height": "auto",
                    "maxWidth": "360px"},
        style_header={"fontWeight": "600", "backgroundColor": "#f3f4f6"},
        style_data_conditional=[{"if": {"filter_query": '{urgent} = "yes"'}, "backgroundColor": "#fff4f2"}],
        **kw)


def stat(label, value):
    return html.Div(className="stat", children=[html.Div(value, className="stat-v"), html.Div(label, className="stat-l")])


# ---------- headline numbers ----------
matches = rows(db, "SELECT * FROM match_log")
matched = sum(1 for m in matches if m["customer_id"])
fuzzy = sum(1 for m in matches if m["method"] == "fuzzy name match")
urgent = rows(db, "SELECT COUNT(*) n FROM emails WHERE urgent = 1")[0]["n"]
# Records whose customer name was written differently from the master list but still got linked
messy = rows(db, "SELECT COUNT(*) n FROM match_log m JOIN customers c ON c.customer_id = m.customer_id "
                 "WHERE m.source != 'inbox' AND m.raw_value != c.name")[0]["n"]
overdue = rows(db, "SELECT COALESCE(SUM(amount_eur),0) s FROM invoices WHERE paid='no' AND days_overdue > 0")[0]["s"]

customers = rows(db, "SELECT customer_id, name FROM customers ORDER BY name")

app = Dash(__name__, title="Unify demo", suppress_callback_exceptions=True)
app.layout = html.Div(className="page", children=[
    html.Div(className="header", children=[
        html.H1("Unify"),
        html.P("One connected view of a small business, built from its inbox, order spreadsheet and invoices. "
               "Demo data: a fictional coffee roaster. Built by Humera Khan."),
        html.Div(f"LLM: {'on (' + os.environ.get('UNIFY_LLM_MODEL', '') + ')' if llm.available() else 'off, running on rules'}"
                 f"  ·  as of {AS_OF}", className="muted"),
    ]),
    html.Div(className="flow", children=[
        html.Div(className="src", children=[html.B("Inbox"), html.Div(f"{len(sources['emails'])} emails")]),
        html.Div(className="src", children=[html.B("orders.csv"), html.Div(f"{len(sources['orders'])} orders")]),
        html.Div(className="src", children=[html.B("invoices.csv"), html.Div(f"{len(sources['invoices'])} invoices")]),
        html.Div("→", className="arrow"),
        html.Div(className="src unified", children=[html.B("Unified"),
                                                    html.Div(f"{matched}/{len(matches)} records linked to a customer")]),
    ]),
    html.Div(className="stats", children=[
        stat("records linked automatically", f"{matched}/{len(matches)}"),
        stat("linked despite messy names", str(messy)),
        stat("urgent emails", str(urgent)),
        stat("overdue to chase", f"€{overdue:,.0f}"),
    ]),
    dcc.Tabs(id="tabs", value="build", children=[
        dcc.Tab(label="Build an app", value="build"),
        dcc.Tab(label="Inbox → actions", value="inbox"),
        dcc.Tab(label="Customer 360", value="c360"),
        dcc.Tab(label="How records were matched", value="match"),
    ]),
    html.Div(id="tab-body", className="card"),
])


@app.callback(Output("tab-body", "children"), Input("tabs", "value"))
def render_tab(tab):
    if tab == "inbox":
        data = rows(db, "SELECT e.date, e.sender_name, c.name AS customer, e.subject, e.intent, e.urgent, "
                        "e.order_refs AS refs, e.suggested_action FROM emails e LEFT JOIN customers c "
                        "ON c.customer_id = e.customer_id ORDER BY e.urgent DESC, e.date DESC")
        for d in data:
            d["intent"] = INTENT_LABEL.get(d["intent"], d["intent"])
            d["urgent"] = "yes" if d["urgent"] else ""
            d["customer"] = d["customer"] or "Not a customer yet"
            d["refs"] = ", ".join(json.loads(d["refs"])) or ""
        return [html.H3("Every email turned into a classified, linked, actionable item"),
                html.P("Urgent items float to the top. Order numbers in the email are linked to the order sheet.",
                       className="muted"), table(data, page_size=10)]
    if tab == "c360":
        return [html.H3("Everything about one customer, from all three sources"),
                dcc.Dropdown(id="cust", value="C001", clearable=False,
                             options=[{"label": c["name"], "value": c["customer_id"]} for c in customers],
                             style={"width": "340px"}),
                html.Div(id="c360-body")]
    if tab == "match":
        data = rows(db, "SELECT m.source, m.record, m.raw_value AS written_as, c.name AS linked_to, m.method, "
                        "m.confidence FROM match_log m LEFT JOIN customers c ON c.customer_id = m.customer_id "
                        "ORDER BY m.confidence ASC")
        for d in data:
            d["linked_to"] = d["linked_to"] or "(not linked)"
        return [html.H3("Every link is explained, lowest confidence first"),
                html.P("So a person can check the uncertain ones instead of trusting a black box.", className="muted"),
                table(data, page_size=12)]
    # Build an app
    return [html.H3("Describe what you need. Unify builds the view."),
            html.Div(className="ask", children=[
                dcc.Input(id="req", type="text", placeholder="e.g. Who owes us money?", debounce=False,
                          style={"flex": "1"}),
                html.Button("Build", id="go", n_clicks=0)]),
            html.Div(className="chips", children=[html.Button(e, id={"type": "ex", "i": i}, className="chip")
                                                  for i, e in enumerate(EXAMPLES)]),
            html.Div(id="app-out")]


@app.callback(Output("c360-body", "children"), Input("cust", "value"))
def c360(cid):
    s = rows(db, "SELECT * FROM customer_summary WHERE customer_id = ?", (cid,))[0]
    orders = rows(db, "SELECT order_id, product, qty_kg, order_date, status, customer_raw AS written_as "
                      "FROM orders WHERE customer_id = ? ORDER BY order_date DESC", (cid,))
    invs = rows(db, "SELECT invoice_id, amount_eur, due, paid, days_overdue, payment_claimed, bill_to_raw AS written_as "
                    "FROM invoices WHERE customer_id = ? ORDER BY due DESC", (cid,))
    mails = rows(db, "SELECT date, subject, intent, urgent, suggested_action FROM emails WHERE customer_id = ? "
                     "ORDER BY date DESC", (cid,))
    for m in mails:
        m["urgent"] = "yes" if m["urgent"] else ""
        m["intent"] = INTENT_LABEL.get(m["intent"], m["intent"])
    flags = []
    if s["overdue_eur"]:
        flags.append(f"€{s['overdue_eur']:,.0f} overdue")
    if s["urgent_emails"]:
        flags.append(f"{s['urgent_emails']} urgent email(s)")
    if any(i["payment_claimed"] for i in invs):
        flags.append("says they paid, ledger not updated")
    for i in invs:
        i["payment_claimed"] = "yes, check bank" if i["payment_claimed"] else ""
    return [
        html.Div(className="stats", children=[stat("orders", str(s["orders"])), stat("kg ordered", f"{s['total_kg']:.0f}"),
                                              stat("unpaid", f"€{s['unpaid_eur']:,.0f}"),
                                              stat("last contact", s["last_contact"] or "-")]),
        html.P(f"{s['contact_name']} · {s['email']} · {s['city']}", className="muted"),
        html.Div([html.Span(f, className="flag") for f in flags] or [html.Span("No issues", className="ok")]),
        html.H4("Emails"), table(mails, page_size=5),
        html.H4("Orders (note how the name was written in the spreadsheet)"), table(orders, page_size=5),
        html.H4("Invoices"), table(invs, page_size=5),
    ]


@app.callback(Output("app-out", "children"), Output("req", "value"),
              Input("go", "n_clicks"), Input({"type": "ex", "i": __import__("dash").ALL}, "n_clicks"),
              State("req", "value"), prevent_initial_call=True)
def build_app(_, __, req):
    trig = ctx.triggered_id
    if isinstance(trig, dict):
        req = EXAMPLES[trig["i"]]
    if not req:
        return html.P("Type a request first.", className="muted"), req
    try:
        spec, how = generate(req)
        sql, params = compile_sql(spec)
    except SpecError as e:
        return html.P(str(e), className="flag"), req
    data = rows(db, sql, params)
    for r in data:  # friendlier display of flags
        if "payment_claimed" in r:
            r["payment_claimed"] = "yes, check bank" if r["payment_claimed"] else ""
        if "urgent" in r:
            r["urgent"] = "yes" if r["urgent"] else ""
    drafts = []
    if spec.action and data:
        # Re-run the same validated filters with every column, so drafts can greet the right contact
        full_spec = type(spec)(**{**spec.to_dict(), "columns": []})
        fsql, fparams = compile_sql(full_spec)
        for r in rows(db, fsql, fparams)[:3]:
            cid = r.get("customer_id")
            if cid:
                r["contact_name"] = rows(db, "SELECT contact_name FROM customers WHERE customer_id = ?", (cid,))[0]["contact_name"]
            drafts.append(html.Pre(draft(spec.action, r), className="draft"))
    return [
        html.H3(spec.title), html.P(spec.explanation, className="muted"),
        table(data, page_size=10) if data else html.P("Nothing matches right now.", className="ok"),
        html.Div(className="grid2", children=[
            html.Div([html.H4("Suggested follow-ups (drafts)"), *(drafts or [html.P("No action for this view.", className="muted")])]),
            html.Div([html.H4("Under the hood"),
                      html.P(how, className="muted"),
                      html.Pre(json.dumps(spec.to_dict(), indent=2), className="code"),
                      html.P("Compiled to parameterised SQL (no free-form SQL is ever run):", className="muted"),
                      html.Pre(f"{sql}\nparams = {params}", className="code")]),
        ]),
    ], req


if __name__ == "__main__":
    app.run(debug=False)

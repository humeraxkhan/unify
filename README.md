# Unify

**One connected view of a small business, built from the places its data actually lives: an inbox, an order spreadsheet and an invoice sheet.**

Small businesses run on scattered information. The same customer is "The Bean Bar Ltd" in one file, "BEAN BAR LTD" in another and "the bean bar" in a third. An email says "we've paid INV-2202" while the ledger still says unpaid. Nobody can see the whole picture without opening five things.

Unify reads those sources, links every record to the right customer, turns emails into structured actions, and then lets you describe a view in plain English ("Who owes us money?") and builds it.

Demo data is a fictional coffee roaster. No real customer data.

## What it does

1. **Ingest** emails and spreadsheets as they are, messy names and all.
2. **Resolve entities:** cleans and compares names (and matches emails by address or domain) to link 29 of 30 records automatically. The one it doesn't link is a genuine new lead. Every link records *how* it was made and *how confident* it is.
3. **Extract** intent and references from emails (late delivery, complaint, payment sent, order change, new lead...) and suggests the next action.
4. **Cross-check sources:** spots when a customer says they've paid but the ledger hasn't caught up.
5. **Build an app from a sentence:** a request becomes an app spec (source, filters, columns, action), which is validated against a whitelist and compiled into **parameterised SQL**. Neither a user nor an LLM can run arbitrary SQL.
6. **Draft follow-ups** for each row: payment reminders, apologies, price lists.

## Rules first, LLM optional

Everything runs on transparent rules with no API key. If you point it at any OpenAI-compatible model, including a free local one, the LLM is tried first, and its output is only used if it passes validation. Otherwise it falls back to the rules.

```bash
# Windows PowerShell, local Ollama
$env:UNIFY_LLM_BASE_URL="http://localhost:11434/v1"
$env:UNIFY_LLM_MODEL="llama3.2:3b"
```

## Run it

```bash
pip install -r requirements.txt
python app.py        # http://127.0.0.1:8050
pytest -q            # 9 tests: matching, extraction, guardrails
```

## Files

- `unify/ingest.py`: reads the inbox and CSVs
- `unify/resolve.py`: entity resolution with explainable matches
- `unify/extract.py`: email intent and reference extraction (rules, optional LLM)
- `unify/store.py`: one linked SQLite database plus a customer summary view
- `unify/apps.py`: plain-English request to validated app spec to safe SQL
- `app.py`: the Dash interface

## What I'd do next

- Connect real sources (Gmail, Google Sheets, Xero) instead of files
- Let users save generated apps and add actions that write back (mark paid, update order)
- Learn from corrections: when someone fixes a wrong match, use it to improve future matching

Built by Humera Khan · [LinkedIn](https://linkedin.com/in/humeraxkhan) · [GitHub](https://github.com/humeraxkhan)

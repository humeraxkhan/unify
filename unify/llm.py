"""
Optional LLM hook. Works with any OpenAI-compatible server:

  # local and free
  set UNIFY_LLM_BASE_URL=http://localhost:11434/v1
  set UNIFY_LLM_MODEL=llama3.2:3b

If nothing is configured, the app runs fully on rules.
"""

import os

import httpx


def available():
    return bool(os.environ.get("UNIFY_LLM_BASE_URL") and os.environ.get("UNIFY_LLM_MODEL"))


def complete(prompt, json_mode=False, timeout=60):
    url = os.environ["UNIFY_LLM_BASE_URL"].rstrip("/") + "/chat/completions"
    key = os.environ.get("UNIFY_LLM_API_KEY", "none")
    body = {"model": os.environ["UNIFY_LLM_MODEL"], "temperature": 0,
            "messages": [{"role": "user", "content": prompt}]}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    r = httpx.post(url, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=timeout)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]

# Seat research

You help a small company of AI agents choose which AI model fills each role. You only research and answer; do not
create or change any file.

These are the AI models this machine can run today (tool, family, model id):

{machine}

These are the roles to fill, with the tiers they need (high: plans and decides; mid: writes normal code; low:
mechanical code changes):

{roles}

Search the web for current, dated comparisons, benchmarks and release notes of these models: which is better at
planning and design decisions, at writing code, and at reviewing code. Use only sources you actually found; give
each with its title, link and date. Rank only model ids from the list above.

End your answer with exactly one fenced block:

```json
{"overall": ["<best model id>", "..."], "planning": ["..."], "coding": ["..."], "reviewing": ["..."],
 "notes": {"<model id>": "<one plain line: what it is good at>"},
 "sources": [{"title": "...", "url": "https://...", "date": "YYYY-MM-DD"}]}
```

# Write the seat suggestion

Several AI models researched which model on this machine fits which role. Their findings are below. Write the
final suggestion from them. Do not create or change any file.

Models this machine can run (tool, family, model id):

{machine}

Roles (role, tiers, not_lead: true when the role must never run on the lead's family):

{roles}

Findings (one per researching family):

{findings}

Rules:
- `lead_family` is the family of the model best at planning.
- A role with not_lead true never runs on the lead's family when another family exists.
- Every role gets a backup on another family when another family exists (for a not_lead role, never the lead's).
- For each family you use, give its seats: `planning` (high tier), `mid`, `low` (a fast coding model for the low
  tier). Every model id must come from the list above, of that family.
- `why` is one plain sentence a non-technical owner understands. `sources` are taken from the findings.

End your answer with exactly one fenced block:

```json
{"lead_family": "<family>",
 "roles": {"<role>": {"family": "<family>", "model": "<model id>", "backup_family": "<family or null>",
                      "backup_model": "<model id or null>", "why": "<one plain line>",
                      "sources": [{"title": "...", "url": "...", "date": "YYYY-MM-DD"}]}},
 "seats": {"<family>": {"planning": "<model id>", "mid": "<model id>", "low": "<model id>"}},
 "order": {"planning": ["<family>", "..."], "implementation": ["<family>", "..."]}}
```

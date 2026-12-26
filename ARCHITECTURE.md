# Architecture

```mermaid
flowchart LR
  A[Genie web page] --> B[genie.py: Gemini agent]
  C[Any MCP client] --> D[/mcp: mcp_server.py/]
  B -->|MCP over HTTP| D
  D --> E[service.py: rules]
  E --> F[(SQLite)]
  E --> G[JSON dataset]
```
One FastAPI app (`main.py`) serves the page, the token endpoint and `/mcp`.

## Why the rules live in code
Any assistant can call the tools, so a prompt cannot be trusted to enforce safety. `service.py` enforces:
- Allergen and diet filtering on menus, cart adds, preview and placing.
- `place_order` needs a confirmation id that belongs to the user, matches the current cart, is under 10 minutes old and unused.
- Totals above 2000 need `confirm_high_value=true`.
- Closed restaurants cannot take orders.
- Restaurant descriptions are never returned by any tool, so instructions hidden in them never reach a model.

The confirmation id proves that a preview happened. It cannot prove that a person said yes, because an external client controls that. Genie adds its own gate: `place_order` runs only if the user replied yes in a later message than the preview, and twice above 2000.

## Ask or act
Genie asks one question when the request has no food preference or refers to something not in the cart. Otherwise it searches, adds one dish, previews and waits.

## Data
Tables: users (hashed token, profile), cart, confirmations, orders. Order status is computed from the order's age (one minute per stage).

ETA = prep time + straight-line distance at 25 km/h.

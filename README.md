# Twiggy Genie

Food ordering for AI assistants over MCP, plus Genie, a web chat that uses the same MCP tools.

Live: https://twiggy-genie-fapd.onrender.com (free instance: the first request after idle can take about a minute)

## Run locally
```
pip install -r requirements.txt
# .env file: GEMINI_API_KEY=your_key
python -m uvicorn main:app
```
Open http://127.0.0.1:8000

## Get a test token
```
POST /api/eval/token
{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
```
Returns `{"token":"..."}`. Send it as `Authorization: Bearer <token>` to `/mcp` (Streamable HTTP).
`diet` is one of veg, jain, eggetarian, nonveg.

## Accounts and REST API
`POST /api/signup` and `POST /api/login` return a token. With it: `/api/profile`, `/api/restaurants`, `/api/cart`, `/api/orders/preview`, `/api/orders`. Full list at `/docs`.

## MCP tools
search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order, track_order, cancel_order

End-to-end check with the official MCP Python SDK client:
```
python test_mcp.py https://twiggy-genie-fapd.onrender.com
```

## Evals
`python evals.py` (server running) runs all 40 sample intents through Genie.
Model: gemini-3.5-flash-lite, local server.

| Metric | Run 1 | Run 2 |
|---|---|---|
| Task success | 30/40 | 33/40 |
| Constraint violations | 0 | 0 |
| Average tool calls | 3.6 | 2.8 |
| Average latency | 5.1 s | 3.5 s |
| Average tokens per intent | 9055 | 6931 |

Cost: run on the Gemini free tier (nothing paid). Latency excludes rate-limit waits.

**Change between runs.** For "jain food, gluten free" (intents 9, 16, 23, 30, 37) Genie asked which restaurant to use although valid dishes existed. The prompt now says to pick one when a food, diet or price is given. All five pass in run 2.

**Remaining failures in run 2**
- 5, 15, 29: the exact dish is not available in that city, so there is nothing to add. The script still counts this as a failure.
- 34: nothing safe under 150 in that city.
- 20: Genie found no dessert under 150.
- 2, 35: passed in run 1 and failed in run 2. Not yet investigated.

Each run is a single pass, so some variation between runs is expected.

## Known limitations
- Sign up, log in and the delivery address are API only (see /docs); the Genie page creates users through the token endpoint.
- Without lat/lng in the profile, ETA is measured from the city centre.
- SQLite on a free host: users, carts and orders are lost on restart. Chat history is in memory.
- Restaurant closing uses `is_open`; `open_hours` is not checked.
- Tool calls stream to the page; the reply text arrives in one piece.

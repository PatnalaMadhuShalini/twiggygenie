# Twiggy Genie

Twiggy Genie is a food-ordering concierge with a Next.js web interface, a FastAPI commerce service, and an authenticated Streamable HTTP MCP server. The catalog comes from the supplied dataset. Orders are simulated and persisted.

## Run locally

The simplest Windows development setup uses SQLite. PostgreSQL is supported through DATABASE_URL and is recommended for deployment. Install Python 3.12 or newer and Node.js 20 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set JWT_SECRET in .env to a random value generated with `python -c "import secrets; print(secrets.token_hex(48))"`. Set ENABLE_EVAL_TOKEN=true only for a trusted local evaluation environment. The existing workspace may already contain a local .env.

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m backend.seed
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In a second terminal

```powershell
Set-Location frontend
npm install
$env:NEXT_PUBLIC_API_URL="http://localhost:8000"
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Open http://localhost:3000. API documentation is at http://localhost:8000/docs and health at http://localhost:8000/health. Sign up in the interface to create an account. The local workspace demo account, if its database is retained, is `demo@twiggy.local` with password `TwiggyDemo123!`. These credentials are for local testing only.

## Local preview without Node dependencies

If npm installation is unavailable, the dependency-free preview uses the same FastAPI backend. With the backend running, start it in a second terminal

```powershell
.\.venv\Scripts\python.exe scripts/serve_preview.py
```

Open http://localhost:3000. This preview is intended for local testing. The deployable frontend is in frontend/pages.

## Dataset

The source files are in `twiggy_genie_v1/`. The seed command reads restaurants.json and dishes.json, checks duplicate IDs, and upserts records in a transaction. External IDs remain unchanged. It can be run repeatedly. The CSV files are retained for reference and intents.json supplies the evaluation cases. The supplied catalog contains 120 restaurants and 3,000 dishes.

## Application

Users can set their diet, allergens, city, budget and default address, search the catalog, converse with Genie, review a live cart, explicitly confirm a short-lived preview and track or cancel eligible orders. The simulator advances persisted status events. Search and ordering apply the same server-side policy. The web agent invokes the same registered tool handlers as MCP clients.

The default agent is deterministic. Set GEMINI_API_KEY and optionally GEMINI_MODEL to enable Gemini native tool calling for request interpretation. A failed provider request falls back to the deterministic interpreter and is logged. No key is needed for local use.

## API

The interactive OpenAPI reference lists request and response details. Authenticated routes require `Authorization: Bearer <token>`.

| Area | Routes |
| --- | --- |
| Authentication | POST /api/auth/signup, POST /api/auth/login, POST /api/auth/logout |
| Profile | GET/PUT /api/profile, GET/POST /api/addresses, DELETE /api/addresses/{id} |
| Catalog | GET /api/restaurants, GET /api/restaurants/{id}, GET /api/restaurants/{id}/menu, GET /api/dishes/search |
| Cart | GET /api/cart, POST /api/cart/items, PUT /api/cart/items/{dish_id} |
| Orders | POST /api/orders/preview, POST /api/orders, GET /api/orders, GET /api/orders/{id}, POST /api/orders/{id}/cancel |
| Agent | POST /api/agent/chat (SSE), GET /api/agent/conversations, GET /api/agent/conversations/{id} |
| MCP | /mcp (Streamable HTTP) |

Set quantity to zero to remove a cart item. Order placement requires the confirmation_id returned by preview. Orders over ₹2,000 also require extra_confirmation=true after additional user approval.

## Evaluation token and MCP

For local testing set ENABLE_EVAL_TOKEN=true and restart the backend. The endpoint creates a fresh user with the supplied profile and returns a regular bearer token. Keep this endpoint disabled on public deployments unless a protected evaluation environment requires it.

```powershell
$body = @{diet="veg"; allergens=@("peanuts"); city="Bengaluru"; budget=500} | ConvertTo-Json
$token = (Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/eval/token -ContentType application/json -Body $body).token
```

Use this token or one from login in the Authorization header. The eight tools are search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order, track_order and cancel_order.

MCP Inspector can connect to `http://localhost:8000/mcp` using Streamable HTTP. Add the Authorization header with the bearer token. For a desktop client that accepts only a command-based server, use the mcp-remote bridge with this configuration, replacing TOKEN with your own short-lived token. Keep the configuration private.

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:8000/mcp", "--header", "Authorization: Bearer TOKEN"]
    }
  }
}
```

Cursor also supports remote HTTP MCP configurations. Use the same URL and Authorization header in its MCP settings. For a public server use HTTPS and configure MCP_ALLOWED_HOSTS and MCP_ALLOWED_ORIGINS as needed. Render's external hostname is recognized automatically.

## Tests and evaluation

With the backend running in local evaluation mode

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests
.\.venv\Scripts\python.exe scripts/run_evals.py --url http://127.0.0.1:8000
```

The evaluation exercises HTTP agent requests and authenticated MCP calls across the provided intents. Results and individual answers are written to evaluation/results.json and evaluation/report.md. The checks cover selected constraints and confirmation behavior, and do not establish full natural-language task correctness. See the generated report for the measured results.

## Deployment

1. Create a Neon PostgreSQL database and copy its pooled connection URL with SSL enabled.
2. Push this repository to a private or public Git repository. In Render, create a Blueprint using render.yaml or create a Docker web service using the root Dockerfile.
3. Set DATABASE_URL to the Neon URL, JWT_SECRET to a strong random secret, and CORS_ORIGINS to the exact HTTPS frontend origin. Keep ENABLE_EVAL_TOKEN=false. The container runs migrations and seeds the database before starting.
4. In Vercel, import the same repository with root directory frontend. Set NEXT_PUBLIC_API_URL to the Render HTTPS service URL, then deploy.
5. Update CORS_ORIGINS on Render to the Vercel origin and redeploy if necessary. Verify /health, signup, cart preview and /mcp over HTTPS.

Docker Compose provides a local PostgreSQL backend alternative

```powershell
docker compose up --build
```

The frontend still runs separately. Ensure .env contains JWT_SECRET. Deployment configuration is prepared; a public deployment requires your hosting accounts and credentials.

## Configuration

| Variable | Purpose |
| --- | --- |
| JWT_SECRET | Required signing secret |
| DATABASE_URL | PostgreSQL URL, or omit for local SQLite |
| CORS_ORIGINS | Comma-separated allowed web origins |
| ENABLE_EVAL_TOKEN | Enables local test-user creation |
| AUTO_SEED | Seed on API startup |
| CONFIRM_TTL_SECONDS | Confirmation lifetime, default 300 |
| SIMULATOR_STEP_SECONDS | Time between simulated transitions |
| GEMINI_API_KEY | Optional Gemini provider key |
| GEMINI_MODEL | Optional model override |
| MCP_ALLOWED_HOSTS | Additional comma-separated MCP hosts |
| MCP_ALLOWED_ORIGINS | Additional comma-separated MCP origins |
| NEXT_PUBLIC_API_URL | Browser-facing backend URL, set in frontend build environment |

## Status and limitations

The catalog, authentication, cart, policy validation, confirmation, order simulation, MCP transport, deterministic agent, web UI and deployment files are implemented. PostgreSQL deployment and the optional live Gemini integration require external services for verification. No real payments, restaurant fulfillment or live GPS are connected. ETA uses a distance estimate and a fixed five-kilometre fallback when coordinates are unavailable. JWT logout removes the client token without revoking already issued tokens. Voice ordering is not implemented.

## AI usage log

The implementation was developed with Codex assistance. The optional Gemini integration is used for structured search interpretation when configured. The local evaluation uses the deterministic interpreter unless a provider key is configured. Dataset descriptions are treated as untrusted text.

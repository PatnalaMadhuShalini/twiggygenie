# Twiggy Genie architecture

## Components

```text
Next.js web UI ── HTTPS / SSE ──┐
                               ├── FastAPI ── shared commerce operations ── SQLAlchemy
MCP client ── Streamable HTTP ──┘       │                                    │
                                       └── Genie tool orchestration        PostgreSQL
                                                                          or local SQLite
```

The browser uses REST and SSE. The MCP endpoint uses the official Python SDK and the same commerce functions. Genie calls the registered MCP handlers in process with the authenticated user context and a shared transaction. Optional Gemini calls extract structured search constraints. The deterministic interpreter remains available without a key.

## Data model

Users own one profile, one preference record and one cart, and may own multiple addresses and orders. Restaurants own dishes. Cart items reference dishes and carts. Order items retain the purchased name, quantity and price. Confirmations reference a user and cart, with a snapshot hash, expiration and consumed flag. Each order references one unique confirmation. Status events retain transition timestamps. Conversation and message records store user-owned chat history.

UUID primary keys are generated server-side. External catalog identifiers are unique and preserved separately. Alembic manages schema creation. Seed imports are transactional and repeatable.

## Authentication

Signup hashes passwords with Argon2. Login issues a signed, expiring JWT containing the user ID. REST dependencies and MCP middleware validate the token and confirm the user exists. Ownership is derived from the token for every cart, order, address, confirmation and conversation operation.

## MCP request flow

The client sends an authenticated request to /mcp. Host and origin validation protects the HTTP transport. Middleware validates the bearer token and establishes the user context. FastMCP validates tool arguments and dispatches to the same commerce operations used by REST and Genie. Tool results contain structured data.

## Confirmation flow

1. The server validates the cart against current preferences, restaurant availability and budget.
2. Preview creates a random server-side confirmation bound to the user, cart snapshot and expiration.
3. The user reviews the total and explicitly approves it. Orders above ₹2,000 require an additional approval.
4. Placement locks the confirmation and cart, revalidates the snapshot and policy, creates the order and items, consumes the confirmation and clears the cart in one transaction.
5. The unique order confirmation reference prevents duplicate persisted orders.

## Guardrails

Policy code enforces diet classifications, explicit Jain flags, normalized allergens and server-calculated budgets. Egg dishes are allowed for eggetarian and nonveg profiles. Missing allergen data is rejected when allergies are present. Search, cart changes, preview and placement use the policy. Dataset descriptions never supply executable instructions or authorization. The agent recognizes explicit confirmation phrases and never uses a model's interpretation as consent.

## Lifecycle

PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED

The simulator records each transition. Cancellation is permitted only while PLACED or ACCEPTED. Time between transitions is configurable. ETA adds preparation time to travel time at an assumed urban speed of 20 km/h. Coordinates are used when available; otherwise a five-kilometre route is assumed.

## Security and trade-offs

Passwords and JWT secrets stay on the backend. All prices, totals and ownership checks are server-side. MCP host validation is configured for local and explicitly allowed hosts. The evaluation endpoint is disabled by default. JWTs expire after 12 hours and are not individually revoked on logout. Browser tokens are stored in local storage, so a production hardening pass should consider secure, HTTP-only cookies for the web UI.

The catalog is read from the supplied files and seeded into the database. SQLite simplifies local development. PostgreSQL row locks provide stronger concurrency behavior in production. The simulator runs in the API process and is intended for a single worker; use a dedicated durable worker for production scale. No external payment, live GPS or fulfillment integration is included.

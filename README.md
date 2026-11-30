# Halcyon Inventory & Supply Chain Fulfilment API

**Ticket:** HS-2026-0872 · **Capstone 5** · **Candidate ID: HS-2087**  
Django 5 + Django REST Framework + PostgreSQL

A containerised backend microservice for managing suppliers, warehouses, products, per-warehouse stock and purchase orders, with JWT authentication, role-based permissions, a standardised error schema, a `/health/` probe, auto-generated OpenAPI docs and a GitHub Actions CI pipeline.

**Domain selection:** Candidate ID **HS-2087** ends in an odd digit, so the project is the **Inventory & Supply Chain Fulfilment API** (per the project brief).

## Contents
- [Quick start (docker-compose)](#quick-start-docker-compose)
- [Local development without Docker](#local-development-without-docker)
- [Architecture & data model](#architecture--data-model)
- [Authentication & roles](#authentication--roles)
- [Sample cURL commands](#sample-curl-commands)
- [Standard error schema](#standard-error-schema)
- [Health endpoint](#health-endpoint)
- [API documentation (Swagger)](#api-documentation-swagger)
- [Database index choices](#database-index-choices)
- [Testing & CI/CD](#testing--cicd)

## Quick start (docker-compose)

```bash
git clone https://github.com/SolomonRantlhago/halcyon-inventory-api.git
cd halcyon-inventory-api
cp .env.example .env            # Windows PowerShell: Copy-Item .env.example .env
# Open .env and fill in POSTGRES_PASSWORD and SECRET_KEY (required, no defaults).
# Generate each value with: python -c "import secrets; print(secrets.token_urlsafe(48))"
docker compose up --build
```

The `web` container waits for PostgreSQL to report healthy, applies migrations, then serves on **http://localhost:8000**.

Create an admin user (superusers receive the `admin` role automatically):

```bash
docker compose exec web python manage.py createsuperuser
```

| URL | Purpose |
| --- | --- |
| `/health/` | Service + database health (no auth) |
| `/api/docs/` | Swagger UI |
| `/api/redoc/` | ReDoc |
| `/api/schema/` | Raw OpenAPI 3 schema |
| `/admin/` | Django admin |

Stop and wipe data: `docker compose down -v`.

## Local development without Docker

```bash
python -m venv venv
# Windows: venv\Scripts\activate
source venv/bin/activate

pip install -r requirements-dev.txt
# Local development only: DEBUG=true allows a throwaway SECRET_KEY and localhost.
# bash:        export DEBUG=true
# PowerShell:  $env:DEBUG = "true"
python manage.py migrate        # uses SQLite unless DATABASE_URL is set
python manage.py createsuperuser
python manage.py runserver
```

Point at PostgreSQL by exporting `DATABASE_URL=postgres://user:pass@host:5432/dbname`.

## Architecture & data model

```
accounts/    custom User (role: admin | standard), registration, JWT endpoints
inventory/   Supplier, Warehouse, Product, StockLevel, PurchaseOrder(+Item) and their API
core/        error handler, permissions, /health/
config/      settings, URLs, WSGI/ASGI
```

| Model | Key fields | Relationships |
| --- | --- | --- |
| `User` | username, unique email, `role` | creates purchase orders |
| `Supplier` | name (unique), email, `is_active` | **M2M** with `Product` |
| `Warehouse` | code (unique), name, city | has many stock levels |
| `Product` | sku (unique, validated), category, unit_price, reorder_level | **M2M** `suppliers` |
| `StockLevel` | quantity | **FK** product, **FK** warehouse, unique pair |
| `PurchaseOrder` | reference, status, notes | **FK** supplier, warehouse, created_by |
| `PurchaseOrderItem` | quantity, unit_cost | **FK** order, **FK** product, unique pair |

**Validation rules:** SKU format (`^[A-Z0-9][A-Z0-9-]{2,31}$`, auto-uppercased), warehouse code format, prices must be greater than zero, quantities cannot be negative, order lines need quantity ≥ 1, one line per product per order, and an order can only contain products the chosen supplier actually supplies (and the supplier must be active).

**Purchase order lifecycle:** `pending → approved → received`, or `cancelled` from pending/approved (owners may cancel only their own *pending* orders; cancelling an approved order requires an admin, otherwise `403`). Transitions run inside a transaction with `select_for_update` row locks. Receiving an order adds each line's quantity to the destination warehouse's `StockLevel` atomically. Invalid transitions return `409`.

## Authentication & roles

JWT via `djangorestframework-simplejwt`. Send `Authorization: Bearer <access-token>`.  
Access tokens last 30 minutes; refresh tokens 1 day.

| Resource | Standard user | Admin |
| --- | --- | --- |
| Suppliers, warehouses, products, stock levels | read | full CRUD |
| Purchase orders | create; read / edit / cancel / delete **own pending** orders (an approved order can no longer be cancelled by its owner) | all orders; approve, receive, cancel pending **or approved** orders |

Self-registration (`POST /api/auth/register/`) always creates a **standard** user; the role cannot be chosen by the client.

## Sample cURL commands

These use bash syntax. On Windows, run them in Git Bash or WSL.

```bash
BASE=http://localhost:8000

# 1. Register a standard user
curl -s -X POST $BASE/api/auth/register/ \
  -H "Content-Type: application/json" \
  -d '{"username":"carol","email":"carol@example.com","password":"Str0ngPass!23"}'

# 2. Log in (use the superuser you created) and capture the access token
ADMIN=$(curl -s -X POST $BASE/api/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"username":"YOUR_ADMIN_USERNAME","password":"YOUR_ADMIN_PASSWORD"}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['access'])")

# 3. Admin creates a supplier, warehouse and product
curl -s -X POST $BASE/api/suppliers/ \
  -H "Authorization: Bearer $ADMIN" -H "Content-Type: application/json" \
  -d '{"name":"Globex Parts","email":"orders@globex.example"}'

curl -s -X POST $BASE/api/warehouses/ \
  -H "Authorization: Bearer $ADMIN" -H "Content-Type: application/json" \
  -d '{"name":"Cape Town DC","code":"CPT1","city":"Cape Town"}'

curl -s -X POST $BASE/api/products/ \
  -H "Authorization: Bearer $ADMIN" -H "Content-Type: application/json" \
  -d '{"sku":"BOLT-M8","name":"M8 Bolt","category":"Fasteners","unit_price":"0.45","reorder_level":200,"suppliers":[1]}'

# 4. Browse, search, filter (any authenticated user)
curl -s "$BASE/api/products/?search=bolt&category=Fasteners&ordering=-unit_price" \
  -H "Authorization: Bearer $ADMIN"
curl -s "$BASE/api/products/low-stock/" -H "Authorization: Bearer $ADMIN"
curl -s "$BASE/api/stock-levels/?warehouse=1" -H "Authorization: Bearer $ADMIN"

# 5. Standard user raises a purchase order
USER_TOKEN=$(curl -s -X POST $BASE/api/auth/token/ \
  -H "Content-Type: application/json" \
  -d '{"username":"carol","password":"Str0ngPass!23"}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['access'])")

curl -s -X POST $BASE/api/purchase-orders/ \
  -H "Authorization: Bearer $USER_TOKEN" -H "Content-Type: application/json" \
  -d '{"supplier":1,"warehouse":1,"notes":"Q4 restock","items":[{"product":1,"quantity":50}]}'

# 6. Admin approves, then receives it (stock increases)
curl -s -X POST $BASE/api/purchase-orders/1/approve/ -H "Authorization: Bearer $ADMIN"
curl -s -X POST $BASE/api/purchase-orders/1/receive/ -H "Authorization: Bearer $ADMIN"

# 7. Permission check: standard user trying to approve → 403 (standard error format)
curl -s -X POST $BASE/api/purchase-orders/1/approve/ -H "Authorization: Bearer $USER_TOKEN"
```

List endpoints are paginated (`?page=2`, 20 per page) and support `?search=` and `?ordering=`.

## Standard error schema

Every error (validation, auth, permission, 404, 409 conflict, unhandled 500) uses one envelope:

```json
{
  "error": {
    "status": 400,
    "code": "validation_error",
    "message": "Validation failed.",
    "details": {"unit_price": ["Unit price must be greater than zero."]},
    "path": "/api/products/"
  }
}
```

| Code | HTTP | Meaning |
| --- | --- | --- |
| `validation_error` | 400 | Invalid input; `details` maps fields to messages |
| `not_authenticated` / `authentication_failed` | 401 | Missing or invalid token / credentials |
| `permission_denied` | 403 | Role does not allow the action |
| `not_found` | 404 | Unknown route or record |
| `conflict` | 409 | Illegal state change, or deleting a record other data depends on |
| `server_error` | 500 | Unexpected failure (details are logged, not leaked) |

Implemented in `core/exceptions.py` (DRF exception handler plus Django `handler404` / `handler500`).

## Health endpoint

`GET /health/` (no auth) runs `SELECT 1` against the database and returns:

```json
{
  "status": "ok",
  "service": "inventory-api",
  "version": "1.0.0",
  "uptime_seconds": 124.31,
  "started_at": "2026-10-08T07:14:32+00:00",
  "timestamp": "2026-10-08T07:16:36+00:00",
  "database": {"status": "up", "vendor": "postgresql", "latency_ms": 1.2}
}
```

If the database is unreachable the endpoint returns **503** with `"status": "degraded"` and `"database": {"status": "down", ...}`. The Docker `HEALTHCHECK` calls this endpoint.

## API documentation (Swagger)

Generated automatically by **drf-spectacular** from the serializers and views:

- Swagger UI → `/api/docs/`
- ReDoc → `/api/redoc/`
- Schema → `/api/schema/`

To try protected endpoints in Swagger UI, get a token from `/api/auth/token/`, click **Authorize**, and paste the access token.

## Database index choices

Indexes speed up reads but cost write time and storage, so each one maps to a real query path.

| Index | Query it serves | Reasoning |
| --- | --- | --- |
| `Product.sku` (unique) | Lookups and duplicate prevention by SKU | The uniqueness constraint creates the index for free; SKU is the natural business key. |
| `Product (name)` | Sorting the product list by name (`?ordering=name`) | Lets PostgreSQL return rows already in name order. It does **not** speed up `?search=`: DRF's `SearchFilter` runs `name ILIKE '%term%'`, and a leading wildcard cannot use an ordinary B-tree index. |
| `Product (category, name)` | `?category=Hardware` list sorted by name | Composite: equality on the leading column, then ordered by `name` without an extra sort. Note: the API filters with `category__iexact` (`UPPER(category)`), so fully serving that filter would need a functional index on `Upper('category')`. |
| `Supplier.name`, `Warehouse.code` (unique) | Lookup / uniqueness | Constraint-backed indexes. |
| `StockLevel (product, warehouse)` (unique) | "Stock of X in warehouse Y"; blocks duplicate rows | One row per pair is a business rule; the constraint's index also serves product-first lookups. |
| `StockLevel (warehouse, quantity)` | "Everything in warehouse Y, lowest stock first" | Warehouse equality then quantity ordering/range for low-stock reporting. |
| `PurchaseOrder (status, -created_at)` | Admin work queues: "pending orders, newest first" | Matches the filter and sort exactly. |
| `PurchaseOrder (created_by, status)` | A user's own orders (default scope for standard users) | Every standard-user request is filtered by `created_by`. |
| `User.role` | Role lookups | Role checks run on the auth path. |
| FK columns (`order`, `product`, etc.) | Joins, cascades, `PROTECT` checks | Django indexes foreign keys by default. |

Deliberately **not** indexed: `unit_price`, `notes`, `is_active` (low selectivity). Add them only if `EXPLAIN ANALYZE` shows a real slow query.

**Search note:** `?search=` does substring matching (`ILIKE '%term%'`). Speeding that up would need a trigram index (PostgreSQL `pg_trgm` with a GIN index). I have not added one because the catalogue is small and it needs a database extension; it is the first index to add if search becomes slow.

## Testing & CI/CD

```bash
coverage run manage.py test
coverage report --fail-under=80
flake8 .
```

`.github/workflows/ci.yml` runs on every push and pull request:

1. **lint** — `flake8`
2. **test** — starts a PostgreSQL 16 service container, checks for missing migrations, runs the suite against a temporary test database, fails if coverage is below 80%
3. **build** — builds the multi-stage Docker image with Buildx (optional push to DockerHub from `main` when secrets are set)

Every run publishes the coverage table in the job summary and uploads it (with an HTML report) as the `coverage-report` artifact on the run's page, so the result can be checked without re-running anything.

### Test results

Last full run (PostgreSQL 16, `coverage run manage.py test`): **55 tests, all passing, 98% coverage** (threshold 80%). `flake8` and `makemigrations --check` are clean.

Order-receipt safety is covered by two tests: a repeated `receive` returns `409` and adds stock once (`test_repeated_receive_is_rejected_and_adds_stock_once`), and two simultaneous `receive` requests on the same order produce one `200` and one `409` with stock increased once (`ConcurrentReceiptTests`, which needs PostgreSQL row locking and is skipped on SQLite). Cancelling an approved order is covered for both owner (rejected) and admin (allowed).

CI status: [latest passing run](https://github.com/SolomonRantlhago/halcyon-inventory-api/actions/runs/46447498186) (lint, test with coverage, Docker build).

### Dockerfile notes
Stage 1 builds wheels; stage 2 installs them with `--no-index` into a slim image, runs as a non-root user, collects static files for WhiteNoise, and serves with gunicorn after an entrypoint that applies migrations.

### Environment variables

`DATABASE_URL`, `POSTGRES_PASSWORD`, `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS` (see `.env.example`).

`SECRET_KEY` is **required**: the service refuses to start without it (only `DEBUG=true` local runs and the test suite may omit it). `ALLOWED_HOSTS` has no default, so set it to your hostnames (comma-separated) in any deployed environment.

With docker compose, `POSTGRES_PASSWORD` and `SECRET_KEY` have no defaults: `docker compose` refuses to start until both are set in `.env`.

---

**Candidate ID: HS-2087** · Halcyon Systems Capstone 5 · Ticket HS-2026-0872
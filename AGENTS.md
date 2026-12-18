# AGENTS.md — Gourmet

## Dev environment

- Everything runs in Docker. Do not run python/npm directly on the host.
- `make init` — builds images, runs migrations, sets up pre-commit.
- `make run` — `docker compose up` (app, db, tailwind).
- `make test` — `docker compose run --rm app pytest`.
- Single file test:
  `docker compose run --rm app pytest gourmet/apps/accounts/tests.py -k test_name`.
- `docker compose run --rm app bash` to enter a container.
- `npm run seed` — `docker compose run --rm app python manage.py seed_today`.
- `npm run test:e2e` — seeds today's data then runs Playwright E2E tests.
- E2E tests in `tests/e2e/` use Playwright against `localhost:8000` (app must be
  running).

## Verification pipeline

`ruff check . && mypy . && pytest` — run all three before considering changes done.

## Config

- Uses `goodconf` — reads `gourmet.yml` at startup, env vars override.
- All available env vars documented in `gourmet/config.py`.
- `DJANGO_ENV` default is `production` — set to `development` in compose.yaml.
- `DJANGO_ENV=production` activates HTTPS redirect, HSTS, secure cookies.
- `REDIS_URL` (compose default `redis://redis:6379/0`) switches the cache to
  `gourmet.cache.FallbackRedisCache`: shared login lockout / PIN / throttle counters across
  workers; if Redis stops answering it degrades to per-process LocMem for 30 s (logged).
  `/-/cache/` reports `redis` / `degraded` / `local` and always returns 200. Empty = LocMem;
  production without it raises deploy warning `gourmet.W003`.
- `MFA_SUPERUSER` (empty = on in production, off in development): superusers must pass a
  TOTP code (`accounts/mfa_views.py` middleware) for web, Django admin and
  `POST /api/auth/login` (`otp` field). `manage.py reset_mfa <email>` clears a lost
  device. E2E runs with it off; tests use `override_settings(MFA_SUPERUSER=True)`.

## Architecture

- Central Ninja API at `gourmet/apps/accounts/api.py` — mounts routers for menu, tables,
  jukebox.
- `TokenAuth`: reads `Authorization: Bearer <token>`, looks up `AuthToken` model.
- `AdminTokenAuth`: same but requires `is_staff=True`.
- All write endpoints require auth; public endpoints use `auth=None`.
- Service layer at `gourmet/apps/*/services.py` — API views delegate here.
- Paginated endpoints use `@paginate` — response shape is
  `{"count": int, "items": [...]}`.

## Branches (sucursales)

- The company is the tenant; `accounts.Branch` is a location inside it. Every tenant gets
  a "Principal" branch on creation (signal + data migration `accounts/0017`).
- Branch-owned: Order, DailyClose, Table, TableLayout, Reservation, JukeboxQueueItem,
  Employee, PurchaseOrder, InventoryMovement (FK `branch`, `on_delete=RESTRICT`).
  Shared by the company: menu, customers (credit, loyalty, history), promotions,
  suppliers, roles, the inventory catalog, recipes and average cost.
- Stock is `inventory.BranchStock` (item × branch; `branch` NULL only for tenantless
  items). Read and write it only through `inventory/stock.py` (`with_stock`, `add`,
  `take`, `transfer`, `branch_for`): the kitchen takes from `order.branch`, purchases
  land in `po.branch`.
- Menu per branch: `menu.BranchProduct` (hide / own price). `menu/branch_menu.py`:
  `for_branch(qs, branch)` for lists (templates show `product.shown_price`),
  `price_for` / `sold_in` when charging; `OrderService.add_item` enforces both.
- `accounts/branches.py`: their default manager (`BranchScopedManager`) filters by the
  request's active branch, set by `BranchMiddleware` (session users) or `TokenAuth`
  (API; `X-Branch: <slug>` for company-wide users). New rows get it in `pre_save`.
  Unscoped: superusers, anonymous/public pages, management commands.
- Use `Model._base_manager` for company-wide checks (uniqueness, IDOR guard, credit);
  `company_wide` / `all_branches()` for views over every branch; `branch_report` for
  `?sucursal=todas|<slug>` reports. Table codes stay unique per company (QR URLs).
- `User.branch` empty = every branch (switcher in the nav, consolidated dashboard);
  set = only that branch (also 404 via `BRANCH_OWNED_KWARGS`).

## App structure

- `gourmet/apps/accounts/` — auth, roles, users.
- `gourmet/apps/menu/` — categories, products. Product includes `tax_type` field (INC_8,
  IVA_19, IVA_5, EXENTO).
- `gourmet/apps/tables/` — restaurant tables.
- `gourmet/apps/orders/` — orders, items, payments. OrderItem snapshots `tax_rate` from
  product. `checkout()` computes `total = subtotal + tax`.
- `gourmet/apps/inventory/` — stock, recipes, movements. `_deduct_inventory` runs on the
  pending→preparing transition; `_reverse_inventory` on revert/cancel transitions.
- `gourmet/apps/jukebox/` — queue + remote player integration.
- Shared: `gourmet/apps/exceptions.py` (exception handlers), `gourmet/apps/schemas.py`
  (MessageOut), `gourmet/apps/middleware.py` (RequestID).

## Colombian tax rules

- Restaurants with table service → **INC 8%** (Impuesto al Consumo). Franchises → **IVA
  19%**.
- Fast food / autoservice / takeout without table service → **IVA 19%**. Catering →
  **IVA 19%**.
- Small restaurants (ingresos < 3.500 UVT ~ $183M COP/year, 1 local) → no INC, no IVA.
- UVT 2026: $52,374 COP.
- Per tenant: `Tenant.tax_regime` (none / inc / iva, superadmin-only) overrides the global
  `TAX_RESPONSIBLE`; under `iva` the default INC_8 products pay IVA 19%. Rates are
  snapshotted per OrderItem, so a regime change only affects items added afterwards
  (`orders/services.py` `tax_rate_for`).
- DEE POS (Documento Equivalente Electrónico) replaces paper tickets — XML + CUFE/QR,
  transmitted to DIAN in real time (not yet implemented in code).

## Testing quirks

- **App tests** use `tests.py` filenames discovered via
  `python_files = ["test_*.py", "*_test.py", "tests.py"]` in pyproject.toml.
- **Server tests** (`tests/server/`) spawn a real gunicorn subprocess per module —
  expensive. First test in each module needs `timeout=3` because Django initialization
  on first request is slow.
- `GUNICORN_CMD_ARGS` from Dockerfile ENV leaks into subprocess env in server tests —
  must override to empty string in test fixture (already done in
  `tests/server/conftest.py`). Same for `REDIS_URL` (pytest-env and the fixture set it
  empty). Real-Redis acceptance test: `REDIS_TEST_URL=redis://redis:6379/15 pytest
  gourmet/test_cache.py`.
- `--reuse-db` is default; use `--create-db` to force recreation.
- `--disable-socket` is default; `--allow-hosts=127.0.0.1,localhost` permits server test
  connections.
- `pytest-env` sets `DEBUG=0`, `SENTRY_DSN=""`, `TEMPLATE_DEBUG=1` for all tests.

## Gotchas

- `python manage.py ensure_superuser` does NOT accept `--noinput` — entrypoint calls it
  without flags.
- `uv sync --locked` in Dockerfile requires `uv.lock` to be in sync with
  `pyproject.toml` — run `uv lock` on host after dep changes.
- `makemigrations` must be run inside the container when models change.
- `/app/.venv` is an anonymous volume: after dependency changes, `docker compose build app`
  is not enough for the running server. Use `docker compose up -d --force-recreate -V app`
  (`restart` keeps the old container and its old `.venv`).
- Production entrypoint runs `check --deploy --database default --fail-level ERROR`:
  the container refuses to start with `ALLOWED_HOSTS=["*"]` (E001) or with business rows
  without tenant (E002). `TENANT_REQUIRED` (on in production) refuses saving them.
  Tenantless rows are fine in dev/tests; tenant staff get 404 on them.
- Pre-commit runs: ruff-check (with --fix), ruff-format, mypy (inside Docker), yamllint,
  cog (generates README sections), prettier (inside Docker with profile), hadolint.

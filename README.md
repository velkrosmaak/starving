# Starving

A small self-hosted shared shopping list (Python/FastAPI) designed to run behind a Cloudflare Tunnel.

## What it does

- One shared, current shopping list for multiple users
- Email-based sign-in (local password auth for dev, or Cloudflare Access identity headers in production)
- Checkbox items that auto-sort by category (dairy, bakery, produce, etc.) and keep checked items at the bottom
- Product image and info lookup when adding items, using Tesco search + the Unwrangle Tesco Product Data API, with Open Food Facts fallback
- Quick-add chips based on the items you buy most often (tracked locally)

## Important notes (Tesco / Cloudflare)

- **Tesco product data / images:** Tesco does not offer a public grocery API for personal projects. Starving first finds a Tesco product URL from Tesco's public search page, then calls the [Unwrangle Tesco Product Data API](https://docs.unwrangle.com/tesco-product-data-api/) to retrieve the product image, brand, price, size and other details. Add your key as `UNWRANGLE_API_KEY` in `.env` (get one at https://console.unwrangle.com). Each successful Unwrangle lookup costs 10 credits. If no key is set or the call fails, the app falls back to images embedded in Tesco search results and then Open Food Facts. The search-page parsing is best-effort and may break if Tesco changes their markup.
- **"Most popular items I buy from Tesco":** there is no supported way to pull your personal Tesco purchase history without private/unsupported APIs. Instead, Starving tracks what *you* add/check off most often and surfaces those as quick-add options. This gives the same "regulars" experience and works reliably.
- **Cloudflare auth:** Cloudflare Access is a good fit when hosting behind `cloudflared`. Put the app behind Access and set `AUTH_MODE=cloudflare`; Starving will trust the authenticated email passed by Access (`Cf-Access-Authenticated-User-Email`). Cloudflare Access commonly uses email one-time PIN or an identity provider (Google/GitHub etc.) rather than app-managed email+password accounts. If you need classic email+password accounts managed by the app itself, use `AUTH_MODE=local`.

## Docker + Cloudflare Tunnel (recommended)

This repo includes a `docker-compose.yml` with:
- `app` (the Starving web app)
- `cloudflared` (Cloudflare Tunnel connector)

### 1) Create your local config files (not committed)

```bash
cp .env.docker.example .env
cp cloudflared/config.example.yml cloudflared/config.yml
cp cloudflared/credentials.example.json cloudflared/YOUR_TUNNEL_UUID.json
```

Edit `.env`:
- set `SECRET_KEY` to a long random value
- keep `AUTH_MODE=cloudflare` when using Cloudflare Access

Edit `cloudflared/config.yml`:
- set your tunnel UUID
- set `credentials-file` to the JSON filename you placed in `cloudflared/`
- set your hostname (e.g. `shopping.yourdomain.com`)

> The real `.env`, `cloudflared/config.yml`, and tunnel credential files are ignored by git (see `.gitignore`). Only the `*.example.*` files are meant to be committed.

### 2) Create the tunnel (one-time, on your machine)

If you don't already have a tunnel/credentials file:

```bash
cloudflared tunnel login
cloudflared tunnel create starving
cloudflared tunnel route dns starving shopping.yourdomain.com
```

Copy the generated credentials JSON into `./cloudflared/` and reference it from `cloudflared/config.yml`.

### 3) Start the stack

```bash
docker compose up -d --build
```

The app is not published to the host by default; `cloudflared` reaches it over the Docker network. Access it via your Cloudflare hostname.

To debug locally without the tunnel, uncomment the `ports:` mapping for `app` in `docker-compose.yml` and open `http://localhost:18000`.

### 4) (Recommended) Protect with Cloudflare Access

In Cloudflare Zero Trust:
- create an Access application for your hostname
- allow the emails/users who should access the list
- (optional) configure JWT settings and set `CF_ACCESS_TEAM_DOMAIN` / `CF_ACCESS_AUD` in `.env` for extra verification

## Local dev (without Docker)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
# edit .env (set SECRET_KEY)
uvicorn app.main:app --reload --port 18000
```

Open http://127.0.0.1:18000

## Dev commands

```bash
pytest
```

## Config

- `.env.example` - local/dev config template
- `.env.docker.example` - Docker config template
- `cloudflared/config.example.yml` - Cloudflare Tunnel config template
- `cloudflared/credentials.example.json` - tunnel credentials file shape (example only)

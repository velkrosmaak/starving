# Starving

A small self-hosted shared shopping list (Python/FastAPI) designed to run behind a Cloudflare Tunnel.

## What it does

- One shared, current shopping list for multiple users
- Email-based sign-in (local password auth for dev, or Cloudflare Access identity headers in production)
- Checkbox items that auto-sort by category (dairy, bakery, produce, etc.) and keep checked items at the bottom
- Product image lookup when adding items (TheMealDB + Open Food Facts + Wikimedia, no key)
- Quick-add chips based on the items you buy most often (tracked locally)
- Live in-page update indicator (polling) when someone else adds/updates items
- Voice/webhook endpoint for adding items from Google Assistant / IFTTT

## Voice add (Google Nest / phone / IFTTT)

You can add items hands-free by calling the webhook endpoint:

- `POST https://starving.lumolabs.uk/api/items/add`
- Auth: set `VOICE_ADD_TOKEN` in `.env` and send it as one of:
  - `X-Voice-Token: <token>` header (recommended)
  - `Authorization: Bearer <token>`
  - `?token=<token>` query param
  - JSON/form field `token`
- Body fields: `name` (or `item`/`text`), optional `quantity`

Example:

```bash
curl -X POST 'https://starving.lumolabs.uk/api/items/add' \
  -H 'Content-Type: application/json' \
  -H 'X-Voice-Token: YOUR_TOKEN' \
  -d '{"name":"cucumbers","quantity":1}'
```

### Google Assistant / Nest setup (practical)

Google Assistant does not call arbitrary webhooks directly, so use IFTTT (or a similar automation service):

1. In IFTTT, create an applet: **If Google Assistant -> Say a phrase with a text ingredient**.
2. Phrase examples: `Add $ to the shopping list` / `Put $ on my shopping list`.
3. Action: **Webhooks -> Make a web request**.
4. URL: `https://starving.lumolabs.uk/api/items/add?token=YOUR_TOKEN` (or use headers/body).
5. Method: `POST`, Content Type: `application/json`.
6. Body: `{"name":"{{TextField}}","quantity":1}`.

Then say: “Hey Google, add cucumbers to the shopping list”.

### Important: Cloudflare Access

If your whole hostname is protected by Cloudflare Access (recommended), external webhook callers like IFTTT will be blocked before they reach the app.

You have two safe options:
- **Recommended:** create a Cloudflare Access policy/bypass for `starving.lumolabs.uk/api/items/add*` that allows the webhook/service (or use an Access service token at the edge), and still keep `VOICE_ADD_TOKEN` enabled in the app.
- **Alternative:** expose a separate unprotected hostname/path only for this endpoint (not the whole app), and keep the long random `VOICE_ADD_TOKEN`.

Do not disable Access for the whole site just for voice adds.

## Important notes (images / Cloudflare)

- **Images:** Tesco scraping was brittle and is replaced. The app now uses **TheMealDB ingredient images** (no key, food-accurate for common ingredients) first, then **Open Food Facts** (packaged goods, no key) and **Wikimedia Commons** (generic produce/food, no key). Openverse is available but off by default because it can return incorrect matches.
- **"Most popular items I buy from Tesco":** there is no supported way to pull your personal Tesco purchase history without private/unsupported APIs. Instead, Starving tracks what *you* add most often and suggests those regulars as autocomplete in the "Add an item" box as you type. This gives the same "regulars" experience and works reliably.
- **Cloudflare auth:** Cloudflare Access is a good fit when hosting behind `cloudflared`. Put the app behind Access and set `AUTH_MODE=cloudflare`; Starving will trust the authenticated email passed by Access (`Cf-Access-Authenticated-User-Email`). Cloudflare Access commonly uses email one-time PIN or an identity provider (Google/GitHub etc.) rather than app-managed email+password accounts. If you need classic email+password accounts managed by the app itself, use `AUTH_MODE=local`.
- **Home-IP Access bypass:** If you configured Cloudflare Access to bypass login from your home IP, Access does not send `Cf-Access-Authenticated-User-Email`, so the app cannot identify you. Set `TRUSTED_HOME_IPS` to your home public IP(s) or CIDR(s) (comma-separated); the app checks Cloudflare's `CF-Connecting-IP` and signs those requests in as `HOME_USER_EMAIL` (default `home@local`). Everyone else still goes through Cloudflare Access and is tracked by their Access email. From a trusted home network, use **Who's shopping?** in the header to pick a per-person identity (name or email), which is stored in a signed session cookie so items added/check off are attributed to that person; **Reset to Home** clears it back to `home@local`. Leave `TRUSTED_HOME_IPS` empty to require Access for every request. If your home IP changes (dynamic ISP IP), update `TRUSTED_HOME_IPS` or allow a CIDR covering it.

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

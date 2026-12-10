# nlb-mcp-tecajnica

[![CI](https://github.com/MKtuzi/nlb-mcp-tecajnica/actions/workflows/ci.yml/badge.svg)](https://github.com/MKtuzi/nlb-mcp-tecajnica/actions/workflows/ci.yml)

An MCP (Model Context Protocol) server that exposes ECB reference exchange rates as three tools:
`tecaj_danes`, `pretvori_znesek`, `zgodovina`. Built as a skills demonstration for the **NLB
"Razvijalec/ka za GenAI"** job application (application deadline 27.12.2026) — it is meant to show
the full lifecycle of a small, production-shaped GenAI tool integration: live-verified external API
usage, typed/validated inputs, error handling, a real test suite with mocked HTTP, CI, containerized
deployment, and documentation — not just a working script.

## Architecture

```mermaid
flowchart LR
    subgraph Clients["MCP clients"]
        CD["Claude Desktop<br/>(stdio)"]
        CC["Claude Code / other client<br/>(Streamable HTTP)"]
    end

    CD -->|stdio| S["tecajnica MCP server<br/>(server.py, MCPServer)"]
    CC -->|"POST :8000/mcp"| S

    S --> T{{"3 tools:<br/>tecaj_danes<br/>pretvori_znesek<br/>zgodovina"}}
    T --> EC["ecb_client.py"]
    EC <--> Cache[("in-memory cache<br/>1h TTL")]
    EC -->|"httpx, retry+backoff<br/>on 5xx / network errors"| ECB["ECB Data Portal API<br/>data-api.ecb.europa.eu"]
```

- **server.py** — three `@mcp.tool()` functions. Validates input, catches domain errors and returns
  a clean `{"napaka": ...}` dict instead of raising; logs warnings/errors to stderr (never stdout —
  stdio transport uses stdout for the protocol itself).
- **ecb_client.py** — all HTTP access to ECB, CSV parsing, the 1h cache, and the retry loop.
- **models.py** — validation (currency shape, date range) and the four domain exceptions.
- Two transports, picked via `MCP_TRANSPORT`: `stdio` (local, Claude Desktop) or `http` (Streamable
  HTTP, used for the Docker deployment).

## Running

### Local in 5 minutes (stdio)

```bash
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"   # Windows; use .venv/bin/pip on Linux/macOS
.venv\Scripts\tecajnica                  # starts on stdio (the default)
```

Run the tests the same way: `.venv\Scripts\pytest --cov=tecajnica`.

### Docker (Streamable HTTP)

```bash
docker compose up -d --build
```

Exposes `POST http://<host>:8000/mcp`. Override with `MCP_PORT`/`MCP_HOST`. Live instance (LAN only,
no port-forward to the internet): `http://192.168.0.133:8000/mcp` (Proxmox LXC 107, see
`Proxmox/stanje.md` in this machine's notes).

### Connecting to Claude

**Claude Code CLI** (verified against `claude mcp add --help`):

```bash
# local stdio
claude mcp add tecajnica -- /path/to/.venv/bin/tecajnica

# remote HTTP (Docker deployment)
claude mcp add --transport http tecajnica http://192.168.0.133:8000/mcp
```

**Claude Desktop**, stdio — edit `claude_desktop_config.json` (Settings → Developer → Edit Config):

```json
{
  "mcpServers": {
    "tecajnica": {
      "command": "C:\\path\\to\\nlb-mcp-tecajnica\\.venv\\Scripts\\tecajnica.exe"
    }
  }
}
```

**Claude Desktop**, remote HTTP — Desktop's config only launches local processes, so bridge to the
LAN server with [`mcp-remote`](https://www.npmjs.com/package/mcp-remote) (needs Node.js; `--allow-http`
because the server is plain HTTP on the LAN). This is the setup shown in the screenshot below:

```json
{
  "mcpServers": {
    "tecajnica": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://192.168.0.133:8000/mcp", "--allow-http"]
    }
  }
}
```

Fully quit Claude Desktop (including the tray icon) and reopen it after editing the config.

## Tool examples (real output, not illustrative)

**`tecaj_danes({"valuta": "USD"})`**
```json
{
  "valuta": "USD",
  "tecaj": "1.0855",
  "datum": "2026-12-10",
  "vir": "ECB"
}
```

**`pretvori_znesek({"znesek": 100, "iz_valute": "USD", "v_valuto": "GBP"})`** — cross-rate through EUR:
```json
{
  "znesek": "100.00",
  "iz_valute": "USD",
  "v_valuto": "GBP",
  "rezultat": "76.65",
  "uporabljen_tecaj": "0.7665",
  "datum": "2026-12-09"
}
```

**`zgodovina({"valuta": "USD", "od": "2026-12-01", "do": "2026-12-09"})`** — weekend dates are absent,
ECB simply never published a rate for them:
```json
{
  "valuta": "USD",
  "zgodovina": [
    {"datum": "2026-12-01", "tecaj": "1.0907"},
    {"datum": "2026-12-02", "tecaj": "1.0856"},
    {"datum": "2026-12-03", "tecaj": "1.0827"},
    {"datum": "2026-12-04", "tecaj": "1.0801"},
    {"datum": "2026-12-07", "tecaj": "1.0865"},
    {"datum": "2026-12-08", "tecaj": "1.0846"},
    {"datum": "2026-12-09", "tecaj": "1.0880"}
  ]
}
```

![Claude Desktop calling pretvori_znesek via the LAN HTTP server](docs/claude-desktop.png)

*Claude Desktop calling `pretvori_znesek` via the LAN HTTP server.*

## Decisions and trade-offs

- **Rounding**: rates are kept at 4 decimals (ECB itself publishes 4-5), converted amounts at 2
  decimals (normal currency precision), both via `Decimal.quantize(ROUND_HALF_UP)` — never float
  arithmetic, to avoid binary-float rounding surprises on money.
- **Retry only on 5xx / network errors, never on 4xx**: a 404 means an unknown currency — retrying it
  would just waste 3x the latency for the same guaranteed failure. Only transient server-side/network
  problems get the exponential backoff (1s, 2s; 3 attempts).
- **1h in-memory cache**: ECB updates reference rates once a day (~16:00 CET, business days only), so
  caching for an hour is "polite" (per ECB's own unwritten rate-limit guidance) without ever serving
  obviously stale data within a session.
- **No auth on the HTTP transport**: it is deliberately LAN-only (no port-forward, see
  `Proxmox/stanje.md`), so there is no network boundary that authentication would actually be
  defending — adding it would be complexity without a corresponding threat model.
- **CSV over SDMX-JSON**: ECB's `format=csvdata` gives flat `TIME_PERIOD`/`OBS_VALUE` columns; the
  `jsondata` alternative is a nested SDMX structure that's considerably harder to parse correctly for
  no benefit here.
- **Banka Slovenije as a documented-only fallback**: `bsi.si` mirrors the same ECB rates, but is not
  implemented — it would add a second code path and a second set of edge cases for a source that is
  itself just downstream of the one already in use.

## Tests and CI

34 tests (`pytest`), 98% coverage (100% on `ecb_client.py`, `models.py`, `logging_setup.py`) — every
ECB call is mocked via `pytest-httpx`, so the suite never touches the real network. `ruff check` runs
alongside `pytest` in GitHub Actions on every push and PR (badge above).

---

## Slovenski povzetek

MCP strežnik, ki prek treh orodij (`tecaj_danes`, `pretvori_znesek`, `zgodovina`) izpostavi ECB
referenčne tečaje. Narejen kot dokaz znanja za prijavo na NLB "Razvijalec/ka za GenAI" — ne gre le za
delujoč skript, ampak za celoten krog: preverjen klic zunanjega API-ja, validacijo vhodov, obravnavo
napak, pravi testni nabor (mockan HTTP, 98 % pokritost), CI in dejansko containersko namestitev na
domačem Proxmox strežniku (samo LAN, brez izpostavljenosti navzven). Arhitektura, primeri klicev in
utemeljitve odločitev so zgoraj (v angleščini, skupaj s kodo in komentarji po dogovoru).

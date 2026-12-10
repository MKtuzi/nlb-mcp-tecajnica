# nlb-mcp-tecajnica

[![CI](https://github.com/MKtuzi/nlb-mcp-tecajnica/actions/workflows/ci.yml/badge.svg)](https://github.com/MKtuzi/nlb-mcp-tecajnica/actions/workflows/ci.yml)

MCP server exposing ECB reference exchange rates. Work in progress — full docs land in step 6.

## Running

**Local (stdio), for Claude Desktop development:**

```
pip install -e ".[dev]"
tecajnica
```

**Docker (Streamable HTTP transport):**

```
docker compose up -d --build
```

Exposes `POST http://<host>:8000/mcp` (MCP Streamable HTTP). Override the port with `MCP_PORT`.
Deployed instance (LAN only): `http://192.168.0.133:8000/mcp`.

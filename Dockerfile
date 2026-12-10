FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN pip install .

# Ne-root uporabnik - MCP strežnik za branje tečajev ne potrebuje root privilegijev.
RUN useradd --create-home --uid 1000 tecajnica
USER tecajnica

ENV MCP_TRANSPORT=http \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000

EXPOSE 8000

CMD ["tecajnica"]

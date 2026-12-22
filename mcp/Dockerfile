FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .
COPY tests/ tests/

# State directory for UID persistence (overridden by the mcp-state volume mount).
# Owned by the unprivileged user so the watcher can persist state.
RUN useradd --system --uid 10001 --no-create-home mcp \
    && mkdir -p /app/state \
    && chown -R mcp:mcp /app

USER mcp

EXPOSE 3000
CMD ["python", "server.py"]

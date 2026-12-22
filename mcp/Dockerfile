FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .
COPY tests/ tests/

# State directory for UID persistence (overridden by the mcp-state volume mount)
RUN mkdir -p /app/state

EXPOSE 3000
CMD ["python", "server.py"]

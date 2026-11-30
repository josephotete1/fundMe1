# Build the static browser assets in a separate stage so Node is only needed at build time.
FROM node:24-bookworm-slim AS web
WORKDIR /app/mobile
ENV EXPO_NO_TELEMETRY=1 EXPO_NO_DOTENV=1 CI=1
COPY mobile/package.json mobile/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY mobile ./
RUN npm run export:web

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV FUNDME_WEB_DIRECTORY=/app/web
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY backend /app/backend
RUN python -m pip install --no-cache-dir ./backend && useradd --system --uid 10001 fundme
# Copy the exported site into the Python image so the backend can serve it on the same origin.
COPY --from=web /app/mobile/dist/web /app/web
USER fundme
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "fundme.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-proxy-headers"]

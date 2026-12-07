FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git && rm -rf /var/lib/apt/lists/*
COPY server/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
RUN useradd --create-home --uid 1000 app
USER app
# Official, unmodified Claude Code, installed with Anthropic's own installer.
RUN curl -fsSL https://claude.ai/install.sh -o /tmp/install.sh && bash /tmp/install.sh
ENV PATH=/home/app/.local/bin:$PATH CLAUDE_CONFIG_DIR=/home/app/.claude DISABLE_AUTOUPDATER=1
RUN mkdir -p /home/app/.claude /home/app/workspace
COPY server/main.py /home/app/server/main.py
COPY --from=web /web/dist /home/app/server/static
WORKDIR /home/app/workspace
EXPOSE 8787
CMD ["uvicorn", "main:app", "--app-dir", "/home/app/server", "--host", "0.0.0.0", "--port", "8787"]

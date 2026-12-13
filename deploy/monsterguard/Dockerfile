FROM python:3.11-slim-bookworm AS base

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Tokens, webhook URLs, and config.yaml are runtime mounts or env vars.
# They are not copied into image layers.
COPY monster_ai ./monster_ai
COPY main.py config.docker.yaml ./

FROM base AS test
ENV PYTHONDONTWRITEBYTECODE=1
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
CMD ["pytest", "-q", "--tb=short", "tests/test_monsterguard_intel_audit.py", "tests/test_guard_scorer.py", "tests/test_discord_self_heal.py", "tests/test_discord_reconnect.py", "tests/test_discord_heartbeat.py", "tests/test_discord_intro.py"]

FROM base AS runtime
ENV MONSTER_CONFIG=/app/config.docker.yaml
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "monster_ai.modules.discord.standalone"]

# MonsterGuard isolated run

Use this directory to run the Discord bot in Docker so the workstation is not the runtime. The image does not contain `discord.token.local`, webhook URLs, or API keys. Pass those at start time. Feed cache and audit logs stay in named volumes (`monsterguard_guard`, `monsterguard_logs`), not in the git checkout.

## Configure secrets outside the image

```bash
cp deploy/monsterguard/.env.example deploy/monsterguard/.env
# Edit .env locally. Do not commit it.
```

`MONSTER_DISCORD_TOKEN` is the bot token. `MONSTERGUARD_WEBHOOK_URL` is optional. `MONSTERGUARD_THREAT_FEEDS` is an optional comma-separated list of public `https://` feed URLs with no API key. Leave it empty to use the built-in OpenPhish and Phishing.Database URLs.

You can also mount a token file read-only instead of putting it in the environment:

```yaml
# deploy/monsterguard/docker-compose.yml (add under monsterguard.volumes)
- ../../discord.token.local:/app/discord.token.local:ro
```

Do not `COPY` that file in the Dockerfile.

## Start the bot

From the repo root:

```bash
docker compose -f deploy/monsterguard/docker-compose.yml up --build
```

Or the standalone stack (optional Ollama for chat):

```bash
docker compose -f docker-compose.guard.yml up --build
```

The container writes:

- `/app/data/guard/threat_intel/cache.json` — local phishing domains
- `/app/data/guard/audit.jsonl` — report-only guild audits

Inspect a volume without copying it into the project tree:

```bash
docker run --rm -v monsterguard_guard:/data alpine ls -R /data
```

The audit is report-only. It does not delete webhooks, kick bots, or edit roles. `audit_auto_remediate` defaults to false and this build still does not perform those actions.

## Tests inside the image

```bash
docker build --target test -f deploy/monsterguard/Dockerfile -t monsterguard:test .
docker run --rm --network none monsterguard:test
```

The test target is not the default image. `docker build -f deploy/monsterguard/Dockerfile` produces the runtime bot image.

## CI

`.github/workflows/monsterguard.yml` installs dependencies, runs the MonsterGuard pytest files, builds the test image, runs those tests with `--network none`, and builds the runtime image. It does not push or deploy on pull requests.

Push runs only for a manual `workflow_dispatch` when `push_image` is true and the repository variable `MONSTERGUARD_PUSH_ENABLED` is `true`. That job uses `GITHUB_TOKEN` for GHCR and does not print it.

Deploy runs only for a manual `workflow_dispatch` when `deploy` is true. If the secret `MONSTERGUARD_DEPLOY_URL` is unset, the job skips. If the secret is set, the job still does not contact a host. No Windows deploy is performed.

Secret and variable names (no values):

- `GITHUB_TOKEN` (built-in, push job only)
- `MONSTERGUARD_PUSH_ENABLED` (repository variable, must be `true` to push)
- `MONSTERGUARD_DEPLOY_URL` (secret, absence skips deploy)

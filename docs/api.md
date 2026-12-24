# REST API (v1)

Start and follow Tachyon jobs from scripts and pipelines (GitLab CI, Azure DevOps, cron, …).

- JSON only, base path `/api/v1/`
- Authentication only with a **personal API token** in the header `Authorization: Bearer <token>`. A browser
  session is not accepted, so the API needs no CSRF token.
- A token has exactly the rights of its owner in each project (Viewer, Operator, Maintainer, Owner). Projects you
  are not a member of answer with `404`.
- Tokens are created under **Your name › API tokens**. They are shown once, stored only as a SHA-256 hash, expire
  after 30, 90 or 365 days (or never) and can be revoked at any time. A *read-only* token can list and read, but
  cannot start or cancel jobs.
- Every job started or canceled through the API is written to the audit log with `"via": "api"` and the name of
  the token.

## Endpoints

| Method | Path | Rights | Description |
|---|---|---|---|
| GET | `/api/v1/me` | any token | User and token information |
| GET | `/api/v1/projects` | any token | Projects you can see, with your role |
| GET | `/api/v1/projects/{slug}/templates` | Viewer | Job templates of the project |
| POST | `/api/v1/projects/{slug}/templates/{id}/runs` | Operator, not read-only | Start a job. Body: `{"mode": "check"}` or `{"mode": "run"}` |
| GET | `/api/v1/projects/{slug}/runs` | Viewer | Latest 100 jobs. Filters: `?status=failed`, `?template=12` |
| GET | `/api/v1/projects/{slug}/runs/{id}` | Viewer | Status, commit, timestamps and host summary of one job |
| GET | `/api/v1/projects/{slug}/runs/{id}/output?after=N` | Viewer | Output lines after line `N` (max. 5000 per call) |
| GET | `/api/v1/projects/{slug}/hosts` | Viewer | Every host with the result of its last job (`state`: `ok`, `changed`, `failed`, `unreachable`). Filters: `?state=failed`, `?q=web` |
| GET | `/api/v1/projects/{slug}/host-facts?name=web-01` | Viewer | Last stored facts of a host (job template with **Store facts**): `host`, `updated_at`, `run`, `facts` |
| GET | `/api/v1/projects/{slug}/workflows` | Viewer | Workflows of the project |
| POST | `/api/v1/projects/{slug}/workflows/{id}/runs` | Operator | Start a workflow (no body). Answers `201` with the workflow run |
| GET | `/api/v1/projects/{slug}/workflow-runs/{id}` | Viewer | Status of a workflow run and of each step, with the job id of template steps |
| POST | `/api/v1/projects/{slug}/runs/{id}/cancel` | Operator, not read-only | Request cancellation |

`mode`: `check` runs `--check --diff` and changes nothing, `run` applies the changes.

If the job template has a survey or asks for values at launch, send them in the same body. Missing required
answers return 400; answers that are not asked for are ignored:

```json
{
  "mode": "check",
  "limit": "web01",
  "tags": "deploy",
  "inventory": 4,
  "vars": {"target_env": "prod", "db_password": "…"}
}
```

Password answers are stored encrypted and never returned; `"vars"` in the job contains only the other answers.

Job status values: `queued`, `running`, `success`, `failed`, `canceled`, `error` (runner error). A job is finished
when `"finished": true`.

`"drift_hosts"` lists the hosts with `changed` in a finished check-mode job (empty for apply jobs), and
`"schedule_id"` is set when a schedule started the job. A nightly check job in your pipeline can therefore fail
on drift with `jq -e '.drift_hosts == []'`.

### Errors

Errors always return JSON: `{"error": "…"}`.

| Code | Meaning |
|---|---|
| 400 | Invalid body or parameter, or the template contains plaintext secrets |
| 401 | Token missing, wrong, expired or revoked (header `WWW-Authenticate: Bearer`) |
| 403 | Your role does not allow this, or the token is read-only |
| 404 | Project, template or job not found, or you are not a member |
| 405 | Wrong HTTP method |

## Examples

```bash
export TACHYON_URL=https://tachyon.example.org
export TACHYON_TOKEN=tch_…   # from Your name › API tokens

# Projects and job templates
curl -s -H "Authorization: Bearer $TACHYON_TOKEN" "$TACHYON_URL/api/v1/projects"
curl -s -H "Authorization: Bearer $TACHYON_TOKEN" "$TACHYON_URL/api/v1/projects/infrastructure/templates"

# Start job template 3 in check mode
curl -s -X POST -H "Authorization: Bearer $TACHYON_TOKEN" -H "Content-Type: application/json" \
  -d '{"mode": "check"}' "$TACHYON_URL/api/v1/projects/infrastructure/templates/3/runs"
```

Example response of a started job (shortened):

```json
{
  "id": 148,
  "project": "infrastructure",
  "template": "Firewall audit",
  "mode": "check",
  "status": "queued",
  "finished": false,
  "url": "https://tachyon.example.org/projekte/infrastructure/laeufe/148/"
}
```

### Wait for the result (bash)

```bash
RUN=$(curl -sf -X POST -H "Authorization: Bearer $TACHYON_TOKEN" -H "Content-Type: application/json" \
  -d '{"mode": "run"}' "$TACHYON_URL/api/v1/projects/infrastructure/templates/3/runs" | jq -r .id)
while :; do
  STATUS=$(curl -sf -H "Authorization: Bearer $TACHYON_TOKEN" \
    "$TACHYON_URL/api/v1/projects/infrastructure/runs/$RUN" | jq -r .status)
  case "$STATUS" in queued|running) sleep 5 ;; *) break ;; esac
done
echo "Job $RUN: $STATUS"
[ "$STATUS" = success ]
```

### GitLab CI

Store the token as a masked and protected CI/CD variable `TACHYON_TOKEN`.

```yaml
deploy:
  stage: deploy
  image: alpine:3.21
  rules:
    - if: $CI_COMMIT_BRANCH == "main"
  before_script:
    - apk add --no-cache curl jq
  script:
    - |
      RUN=$(curl -sf -X POST -H "Authorization: Bearer $TACHYON_TOKEN" -H "Content-Type: application/json" \
        -d '{"mode": "run"}' "$TACHYON_URL/api/v1/projects/infrastructure/templates/3/runs" | jq -r .id)
      echo "Tachyon job $RUN"
      while :; do
        STATUS=$(curl -sf -H "Authorization: Bearer $TACHYON_TOKEN" \
          "$TACHYON_URL/api/v1/projects/infrastructure/runs/$RUN" | jq -r .status)
        case "$STATUS" in queued|running) sleep 5 ;; *) break ;; esac
      done
      curl -sf -H "Authorization: Bearer $TACHYON_TOKEN" \
        "$TACHYON_URL/api/v1/projects/infrastructure/runs/$RUN/output" | jq -r '.lines[].text'
      test "$STATUS" = success
```

### Azure DevOps

```yaml
steps:
  - bash: |
      RUN=$(curl -sf -X POST -H "Authorization: Bearer $(TACHYON_TOKEN)" -H "Content-Type: application/json" \
        -d '{"mode": "check"}' "$(TACHYON_URL)/api/v1/projects/infrastructure/templates/3/runs" | jq -r .id)
      echo "##vso[task.setvariable variable=TACHYON_RUN]$RUN"
    displayName: Start Tachyon job
```

## Security notes

- Treat tokens like passwords: never commit them, store them as secret pipeline variables.
- Prefer one token per pipeline with a clear name, so you can revoke it alone and see it in the audit log.
- Use read-only tokens for dashboards and monitoring.
- If a token leaks, revoke it under **Your name › API tokens**; it stops working immediately.

Approvals in workflows can only be given in the browser, on purpose: a pipeline token must not approve its own
changes.

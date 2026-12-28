# Deploying RepoPilot

[Project overview](../README.md) · [Architecture](architecture.md)

## Run the release locally

Use the [root Dockerfile](../Dockerfile) for the dashboard and API together. The [backend image](../backend/Dockerfile) serves the API alone. The combined container runs as UID 10001 and uses port 8000 unless the host supplies `PORT`.

```powershell
docker build -t repopilot-web .
docker run --rm -d --name repopilot-check -p 127.0.0.1:8002:8000 -e REQUIRE_REVIEW_CODE=1 -e REVIEWS_PER_MINUTE=0 repopilot-web
```

Wait for the container to become healthy. Open [the local dashboard](http://127.0.0.1:8002), then check the API.

```powershell
$base = "http://127.0.0.1:8002"
Invoke-RestMethod "$base/api/health" | ConvertTo-Json
Invoke-RestMethod "$base/api/capabilities" | ConvertTo-Json
$result = Invoke-RestMethod "$base/api/evaluations"
$result | Select-Object suite, passed, total
if ($result.suite -ne "offline-v6" -or $result.total -ne 23 -or $result.passed -ne $result.total) {
    throw "Unexpected evaluation results"
}
docker stop repopilot-check
```

The example intentionally disables Full review. Quick scan remains available. For local AI testing, copy [backend/.env.example](../backend/.env.example) to an untracked `backend/.env` only if one does not already exist. Update the values privately. Restart FastAPI or pass `--env-file backend/.env` to Docker in place of the two example environment flags.

## Render configuration

Use a Docker web service on the release branch with the repository root as build context, `./Dockerfile` as the image definition and `/api/health` as the health check. Keep the image start command. The root image serves the UI and API on one origin.

| Setting | Behavior |
| --- | --- |
| GROQ_API_KEY | Server secret for Full review. Leave unset for Quick scan only. |
| GITHUB_TOKEN | Optional server token with read access to public repositories only. The browser scanner uses its own GitHub quota. |
| REQUIRE_REVIEW_CODE | Set to 1 on hosted instances. Render detection also enables protection. |
| REVIEW_ACCESS_CODES | Comma-separated private codes. Use a distinct random 32 to 128 character ASCII alphanumeric code per user, up to 100 codes. |
| REVIEWS_PER_MINUTE | Global per-worker rate. Set to 0 to disable Full review. The code default is 12. |
| REVIEWS_PER_CODE_MINUTE | Protected review limit per code, default 2. |
| REVIEWS_PER_CODE_DAY | Protected review limit per code per UTC day, default 5. |
| REVIEWS_PER_DAY | Protected review limit across codes per UTC day, default 20. |
| DAILY_COMPLETION_LIMIT | Completion token allowance per worker, default 163840. |
| FRONTEND_ORIGINS | For split deployments, list exact permitted browser origins separated by commas. |

Keep credentials in server environment settings. Generate codes privately with a password manager. Replace any exposed code, remove its old value and redeploy. A browser uses only the review code. Never put provider credentials in Vite settings, a repository, a screenshot or an exported report.

Each protected request reserves 8,192 completion tokens for two reviewers and their retry allowances. Failed upstream calls still consume reservations. These counters reset on restart and do not span replicas. Use durable shared quotas for multiple workers, gateway request limits and provider spending controls. The reservation excludes input tokens.

## Verify a rollout

1. Compare the live deployment commit with the intended Git commit and check the four CI jobs. If the host missed the push, deploy the verified commit manually.
2. Repeat the API checks with the public HTTPS origin as the base URL. A healthy process alone does not verify the dashboard, provider credentials or deployed suite version.
3. Open the dashboard and run a Quick scan. Confirm that the repository name, skipped files and evidence refer to the requested project.
4. When Full review is enabled, require a code and verify that an unauthenticated request returns 401. Run one authorized review. Check citations, reviewer usage and trace before sharing a report.
5. If a release fails, disable Full review with REVIEWS_PER_MINUTE=0 when necessary, redeploy the last working revision and verify its own suite version and capabilities.

A 429 response can indicate a quota or capacity limit. For 502, 503 or 504 errors, read the returned detail before retrying. If the browser stops waiting, check whether server work is still in progress before starting another review.

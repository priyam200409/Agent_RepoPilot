# RepoPilot

RepoPilot turns a small public GitHub repository into an engineering and portfolio review. It separates observations, deterministic scores and model suggestions so a developer can inspect the reasons behind each action.

## Try it locally

Use Python 3.13 and Node 24. Run from the repository root in PowerShell.

```powershell
py -3.13 -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q
.\backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --port 8000
```

In another terminal run `npm --prefix frontend ci` and `npm --prefix frontend run dev`. Open http://localhost:5173 and choose **Evaluations**. This demo works without a key. For AI reviews set GROQ_API_KEY in the backend environment or in an untracked backend/.env and restart the API. Optional `GITHUB_TOKEN` in the same backend environment enables authenticated GitHub requests. Use only public read access. Keep both keys out of Git, logs and browser code. Enter the URL of a small public GitHub project. Inspect the skipped files, scores, trace and citations before acting on suggestions. Download JSON for an offline copy.

![Offline checks in the local dashboard](docs/evaluations.png)

## How it works

The Vite/React dashboard in frontend/src calls FastAPI in backend/app. [Architecture and guardrails](docs/architecture.md) describes the LangGraph planner, conditional tools, two Groq reviewers and deterministic scoring. Scores reflect the inspected sample. The overall score is the rounded mean of engineering and recruiter scores. Testing and security hygiene have separate indicators.

| Endpoint | Purpose |
| --- | --- |
| GET /api/health | Process health |
| GET /api/evaluations | Fixed offline cases with individual results |
| POST /api/analyze | Accepts `{"repository_url":"https://github.com/owner/repo"}` and returns a validated report |

API schemas and interactive requests are available at http://localhost:8000/docs.

## Evaluation results

Run the backend tests and the offline-v5 suite for evidence validation, test detection, scoring and recommendation checks. Run `node --test frontend/scan.test.mjs` for browser scanner and import checks. These deterministic checks do not measure live model accuracy.

## Deployment checklist

Build the backend with `docker build -t repopilot-api backend`. Run locally with `docker run --rm -p 127.0.0.1:8000:8000 -e GITHUB_TOKEN -e GROQ_API_KEY repopilot-api` after setting the key in your shell. The image reads PORT (default 8000). Set FRONTEND_ORIGINS to the exact HTTPS frontend origin, comma-separated for multiple origins. Build the frontend with VITE_API_URL set to the HTTPS API origin, using frontend as the project root, npm ci, npm run build and dist as the publish directory. Never place secrets in VITE variables.

Before public traffic, verify the container workflow, configure gateway rate limits, request size limits and a provider spend cap. Check HTTPS, CORS, the health and evaluations routes, then perform a live analysis and compare its citations with the source. The CI workflow runs tests, dependency audits, frontend lint/build and an image smoke test. Deployment is manual.

## Limits and future work

Public projects only. Static indicators cannot establish test outcomes, code coverage or absence of vulnerabilities. Unauthenticated GitHub API limits can interrupt analysis. Future work includes calibrated live reviewer evaluations on labeled repositories and deployment monitoring.

Built by Priyam Srivastava.

## Dashboard and API in one container

From the project root run `docker build -t repopilot-web .` then `docker run --rm -p 127.0.0.1:8000:8000 -e GITHUB_TOKEN -e GROQ_API_KEY repopilot-web`. Open http://127.0.0.1:8000. For hosting, use the root Dockerfile, configure PORT and the exact FRONTEND_ORIGINS, use /api/health as the health check and store provider keys only as service secrets. Start with a private service. Before public access enforce identity, per-user quotas and provider spending limits. REVIEWS_PER_MINUTE defaults to 12 across one process. Replicas do not share this limit.

Quick scan uses the browser's unauthenticated GitHub quota, up to 2,000 blob entries and a 100 KiB root README.md limit. Quick scan checks up to three workflow files (100 KiB each) and the first 20,000 README characters. It estimates engineering and recruiter readiness using the backend point weights. File paths are only candidates. A workflow command does not establish that tests passed. Testing and security use separate path checklists. Older imported scans retain their original scores. The full review uses the backend rubric and sends selected facts to Groq. Compare scores only within the same mode. Imports check structure and arithmetic without authenticating the report source. History is in memory and clears on reload.

## Hosted review access

Quick scan works without a provider key. Render requires an access code for Full review. On other hosts set REQUIRE_REVIEW_CODE=1. Keep REVIEWS_PER_MINUTE=0 until ready. Configure GROQ_API_KEY and REVIEW_ACCESS_CODES as server secrets. Generate a distinct random code per reviewer with Python secrets.token_hex(32) and separate multiple codes with commas. Only use the review code over HTTPS. Never enter a provider key in the browser. Set REVIEWS_PER_MINUTE to a positive value to enable reviews.

The default protected limits are two requests per code per minute, five per code per UTC day and twenty total per UTC day. Configure REVIEWS_PER_CODE_MINUTE, REVIEWS_PER_CODE_DAY and REVIEWS_PER_DAY for a single process. DAILY_COMPLETION_LIMIT defaults to 163840 completion tokens, reserving both reviewers and retries upfront even on failed requests. Counters reset on restart and are local to each worker. Use shared durable limits for multiple instances and set provider spend limits separately. Input tokens are outside this reservation.

Import checks include score totals and matching finding citations. A consistent export can still be fabricated. Verify important results against the inspected revision.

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

The local release check passed 150 backend tests and all 13 offline-v2 cases. Cases cover tool choice, README and test signals, secret-like literals, instruction isolation, scoring, URL and size limits, schema rejection, unsupported coverage action merging, test configuration detection and recommendation ordering. A deliberate URL validation regression is tested separately to verify that the suite detects it. Chromium checks at 375 and 1366 pixels used simulated upstream services. These results do not estimate live model accuracy, cost or latency.

## Deployment checklist

Build the backend with `docker build -t repopilot-api backend`. Run locally with `docker run --rm -p 127.0.0.1:8000:8000 -e GITHUB_TOKEN -e GROQ_API_KEY repopilot-api` after setting the key in your shell. The image reads PORT (default 8000). Set FRONTEND_ORIGINS to the exact HTTPS frontend origin, comma-separated for multiple origins. Build the frontend with VITE_API_URL set to the HTTPS API origin, using frontend as the project root, npm ci, npm run build and dist as the publish directory. Never place secrets in VITE variables.

Before public traffic, verify the container workflow, configure gateway rate limits, request size limits and a provider spend cap. Check HTTPS, CORS, the health and evaluations routes, then perform a live analysis and compare its citations with the source. The CI workflow runs tests, dependency audits, frontend lint/build and an image smoke test. Deployment is manual.

## Limits and future work

Public projects only. Static indicators cannot establish test outcomes, code coverage or absence of vulnerabilities. Unauthenticated GitHub API limits can interrupt analysis. Future work includes calibrated live reviewer evaluations on labeled repositories and deployment monitoring.

Built by Priyam Srivastava.

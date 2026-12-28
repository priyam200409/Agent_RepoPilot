# RepoPilot

[![RepoPilot CI](https://github.com/priyam200409/Agent_RepoPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/priyam200409/Agent_RepoPilot/actions/workflows/ci.yml)

RepoPilot reviews public GitHub repositories and turns the evidence into a prioritized improvement plan. Use it to check whether contributors can set up a project, find tests and understand what CI runs.

**[Open RepoPilot](https://repopilot-ai-o7ud.onrender.com)** · [Architecture and guardrails](docs/architecture.md) · [Deployment](docs/deployment.md) · [Frontend](frontend/README.md)

![RepoPilot dashboard showing the built-in Atlas API sample, its score breakdown and suggested improvements](docs/dashboard.png)

## Usage

1. Paste a public repository URL such as `https://github.com/priyam200409/jobpulse`. Use the repository root without a branch or file path.
2. Choose **Quick scan** for a first look. **Full review** appears when the backend has AI access configured. Hosted reviews require a private review code.
3. Open **Actions** and expand **Why this matters**. Check **Scores** for the point breakdown and **Evidence** for the inspection scope. Full reviews also include reviewer findings and an execution trace.
4. Export the report as JSON to keep it. History holds the ten most recent reports in memory and clears on reload.

| | Quick scan | Full review |
| --- | --- | --- |
| Runs in | Browser using the GitHub API | FastAPI with a LangGraph workflow |
| Scope | Up to 2,000 files, root README and up to three supported CI files | Up to 200 files in the tree, 100 KiB per selected file and 2 MiB of content |
| Analysis | Path patterns, headings and CI command markers | Static checks, Python structure where applicable, engineering and recruiter reviews |
| AI use | None | Selected facts sent to Groq |
| Access | Public, subject to GitHub rate limits | Server credentials and a review code on Render |

## How scoring works

RepoPilot calculates scores in code. The two AI reviewers suggest improvements and cite evidence. The overall score is the rounded average of engineering and recruiter readiness. For example, 45 and 55 give an overall score of 50.

| Signal | Engineering | Recruiter readiness |
| --- | ---: | ---: |
| Dependency manifest | 20 | 15 |
| CI configuration | 25 | 10 |
| Test files | 15 | 15 |
| At least five eligible text files | 10 | 10 |
| Container configuration | 15 | 0 |
| Tests and a CI test command | 15 | 0 |
| Nonempty root README | 0 | 15 |
| Setup and usage headings | 0 | 20 |
| Supporting documentation | 0 | 15 |

Testing and security hygiene are separate checklists. Compare them within the same mode. Quick scan relies more on paths, while Full review checks file contents. A test candidate does not establish that tests passed. A missing heading can mean the author used a different label. Review skipped files before acting on a recommendation.

## Local setup

Use Python 3.13 and Node.js 24 to match CI. Run these PowerShell commands from the repository root. Quick scan and offline evaluations need no provider credentials.

```powershell
py -3.13 -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.lock
npm --prefix frontend ci
.\backend\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --port 8000
```

In a second terminal run `npm --prefix frontend run dev`. Open [the dashboard](http://localhost:5173) or [FastAPI docs](http://localhost:8000/docs).

For the combined app, run `docker build -t repopilot-web .` and then `docker run --rm -p 127.0.0.1:8000:8000 repopilot-web`. Open [localhost:8000](http://localhost:8000). See [deployment and access settings](docs/deployment.md) to enable Full review.

## Testing

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests -q
.\backend\.venv\Scripts\python.exe -m pip check
npm --prefix frontend run lint
node --test frontend/scan.test.mjs
npm --prefix frontend run build
```

The release checks cover 163 backend tests and 12 frontend tests. The backend suite includes the 23 cases in [offline-v6](backend/app/evaluations.py). These check specific behaviors including secret redaction, prompt isolation, test recognition and scoring. They do not measure live AI accuracy. CI also audits dependencies and smoke-tests the combined container.

<details>
<summary>View the offline evaluation results</summary>

![RepoPilot showing 23 of 23 offline checks passing](docs/evaluations.png)

</details>

## API

| Method and route | Purpose |
| --- | --- |
| `GET /api/health` | Check API availability |
| `GET /api/capabilities` | Check whether Full review is enabled and whether a code is required |
| `GET /api/evaluations` | Inspect the cached offline suite |
| `POST /api/analyze` | Submit a public repository for Full review |

Send JSON such as `{"repository_url":"https://github.com/priyam200409/jobpulse"}`. Protected deployments require an `Authorization: Bearer <review-code>` header. Never send a Groq or GitHub key as a review code.

Built by [Priyam Srivastava](https://github.com/priyam200409).

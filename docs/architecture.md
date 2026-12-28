# How RepoPilot produces a report

[Project overview](../README.md) · [Deployment](deployment.md)

## Two analysis paths

```mermaid
flowchart TD
    UI[React dashboard] --> Q[Quick scan]
    Q --> Browser[Browser reads GitHub tree and selected blobs]
    Browser --> Estimate[Estimate scores and suggest actions]
    UI --> API[FastAPI Full review]
    API --> Gate[Validate request, access and quotas]
    Gate --> Snapshot[Read public GitHub snapshot]
    Snapshot --> Plan[LangGraph planner]
    Plan --> Checks[Run applicable static checks]
    Checks --> Facts[Select facts for each reviewer]
    Facts --> Eng[Engineering review]
    Eng --> Rec[Recruiter review]
    Rec --> Verify[Validate citations and filter findings]
    Verify --> Scores[Calculate scores and merge actions]
    Scores --> Report[Report with inspection scope]
    Estimate --> Report
```

The browser scanner in [scan.js](../frontend/src/scan.js) reads public metadata and the default branch tree. It checks eligible file paths, up to 20,000 README characters and up to three workflow files. Selected blobs have a 100 KiB limit. Partial scans disclose skipped checks. The browser sends no Quick scan requests to Groq.

## Full review

1. [FastAPI](../backend/app/main.py) accepts a single repository URL. It checks request size, access, rate limits and the three analysis slots per worker.
2. The [GitHub loader](../backend/app/github_loader.py) verifies public visibility and rejects truncated or oversized trees. It reads selected blobs by revision and reuses connections and verified blobs within a snapshot. It skips symlinks, sensitive paths and generated content.
3. The [graph](../backend/app/graph.py) selects checks from the available files. Python syntax is parsed in a separate interpreter. RepoPilot does not import repository modules, install project dependencies or run submitted tests.
4. [Evidence selection](../backend/app/reviewer.py) removes duplicate facts and excludes branch names, test paths, workflow paths and README prose from prompts. Recruiter prompts also exclude security, code and containerization metrics. Each role receives up to 6,000 bytes of evidence and can generate up to 2,048 tokens per attempt. The configured model is `openai/gpt-oss-120b` through Groq.
5. Each reviewer has a 25-second SDK timeout and at most two attempts. Format and category corrections share the retry allowance. Unsupported citations fail validation. Summaries come from observed facts. A reviewer can have no retained findings after filtering.
6. Code calculates component scores and merges matching actions while preserving the highest priority and source IDs. [Report validation](../backend/app/schemas.py) checks references and score totals. The trace records durations and skipped stages. Missing token usage remains unknown.

## Reading the results

A workflow file is evidence of configuration. A matching test command is stronger evidence of automation. Neither proves execution. A missing security policy is a documentation observation, and a secret indicator requires human review. Static checks can miss issues.

The offline suite runs on fixed inputs without live GitHub or model calls. For a live accuracy study, keep repository revisions fixed, label findings independently and compare repeated runs. Track missed issues, unsupported claims, latency and token use separately. A valid JSON report can still contain a mistaken suggestion.

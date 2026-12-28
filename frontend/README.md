# RepoPilot dashboard

[Project setup](../README.md) · [Deployment](../docs/deployment.md)

The dashboard uses React, Vite and Lucide icons. Run these commands from the repository root with Node.js 24.

```powershell
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open [localhost:5173](http://localhost:5173). The local dashboard looks for FastAPI at `http://localhost:8000`. The root Dockerfile sets `VITE_API_URL=/` at build time for a shared origin. A separate frontend deployment needs the HTTPS API origin in that variable. Vite embeds public build settings in JavaScript. Keep credentials out of them.

## Where to make changes

- [App.jsx](src/App.jsx) manages scan status, access codes, history, report views, import and export.
- [scan.js](src/scan.js) validates repository URLs, reads bounded GitHub responses, scores Quick scans and checks imported reports.
- [App.css](src/App.css) and [index.css](src/index.css) define the layout, themes and responsive styles.
- [scan.test.mjs](scan.test.mjs) covers URL rejection, heading detection, scoring, incomplete scans and report integrity.

## Verify a change

Run `node --test frontend/scan.test.mjs`, `npm --prefix frontend run lint` and `npm --prefix frontend run build`. Stop the local Vite server before running a clean install on Windows if a native binding is locked.

Check the sample report and a real public repository on desktop and mobile. Export a report, reload and import it. Confirm a corrupted score is rejected. A failed Full review offers an explicit Quick scan option. It should never quietly display a Quick scan as an AI result.

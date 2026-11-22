# Neon function 0.9.2 — prepared, not deployed

Sessions are no longer time-limited. The Mac worker reports presence while
DaVinci Resolve is open and marks the session offline when Resolve quits.
MCP tools then return “Resolve not running” immediately. The daily session
budget is unchanged.

1. Apply `migrations/004-worker-online.sql` to the existing GrokbotDavinci
   database on branch `br-delicate-tooth-bejk4rk2`. Do this before deploying
   the function (`claim` now writes the new `online` column).
2. Deploy the already-built bundle (repo path
   `../dist/grokbot-davinci-neon-0.9.2-function.zip`, `index.mjs` at the zip
   root) as Neon function `resolve`, Node.js 24.
3. Keep the existing function secrets and host:
   `DAVINCI_CLIENT_TOKEN`, `DAVINCI_WORKER_TOKEN`, `DAVINCI_ALLOWED_HOST`.
   `DATABASE_URL` stays injected by Neon. Do not rotate tokens for this change.
4. After the new isolate is serving, install the 0.9.2 Mac worker so it can
   call `POST /worker/presence`. An older worker still stops when Resolve
   quits, but the relay will not be told until 0.9.2 is installed.

Do not upgrade the Neon plan automatically if a quota error appears.

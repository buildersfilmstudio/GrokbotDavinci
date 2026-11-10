# Neon function 0.7.0 — prepared, not deployed

This is required before the 0.7.0 Mac worker will work. The live function still
requires a time-limited `X-Worker-Session` header; the new worker no longer sends one.

1. Apply `migrations/003-worker-presence.sql` to the existing GrokbotDavinci
   database on branch `br-delicate-tooth-bejk4rk2`. Do not drop `gbd_sessions`.
2. Deploy the already-built bundle (repo path
   `../dist/grokbot-davinci-neon-0.7.0-function.zip`, `index.mjs` at the zip
   root) as Neon function `resolve`, Node.js 24.
3. Keep the existing function secrets and host:
   `DAVINCI_CLIENT_TOKEN`, `DAVINCI_WORKER_TOKEN`, `DAVINCI_ALLOWED_HOST`.
   `DATABASE_URL` stays injected by Neon. Do not rotate tokens for this change.
4. After the new isolate is serving, then run the Mac 0.7.0 installer.

Do not upgrade the Neon plan automatically if a quota error appears.

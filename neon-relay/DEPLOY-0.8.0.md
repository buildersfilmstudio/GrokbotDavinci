# Neon function 0.8.0

Adds the `bin` edit kind, the `bins` inspect domain and track/media paging
arguments on `inspect_resolve` (the relay schema previously rejected `offset`,
`limit`, `track_type`, `track_index`, `media_offset`, `media_limit`).

No database migration. Deploy `../dist/grokbot-davinci-neon-0.8.0-function.zip`
(`index.mjs` at the zip root) as Neon function `resolve`, Node.js 24, on branch
`br-delicate-tooth-bejk4rk2`, keeping the existing secrets
(`DAVINCI_CLIENT_TOKEN`, `DAVINCI_WORKER_TOKEN`, `DAVINCI_ALLOWED_HOST`).
Do not rotate tokens or upgrade the Neon plan.

Relay and worker are independent: a 0.7.0 worker simply reports the `bin` kind
as unsupported; a 0.7.0 relay rejects the new arguments.

# Neon function 0.9.0

Adds the 13 clip-level edit kinds (30 total) and the `api_probe`, `effects`, `item`,
`grade`, `frame` and `thumbnails` inspect domains. The inspection schema gains `frame`,
`frames`, `max_dimension`, `quality`, `roi`, `media_type` and `query`.

No database migration. Deploy `../dist/grokbot-davinci-neon-0.9.0-function.zip`
(`index.mjs` at the zip root) as Neon function `resolve`, Node.js 24, on branch
`br-delicate-tooth-bejk4rk2`, keeping the existing secrets
(`DAVINCI_CLIENT_TOKEN`, `DAVINCI_WORKER_TOKEN`, `DAVINCI_ALLOWED_HOST`).
Do not rotate tokens or upgrade the Neon plan.

A 0.8.0 relay rejects the new kinds and arguments; a 0.8.0 worker reports them as invalid.
Install the worker and deploy the relay together.

# Neon function 0.9.1

Adds the `fusion_comp` edit kind (31 kinds), the `restore_comp` argument on `sharpen`, and
`comp_names`/`comp_count` in the `fusion` read. The Python worker rejects `fusion_comp` until
0.9.1 is installed on the Mac; the relay must be on 0.9.1 to forward it.

No database migration. Deploy `../dist/grokbot-davinci-neon-0.9.1-function.zip`
(`index.mjs` at the zip root) as Neon function `resolve`, Node.js 24, on branch
`br-delicate-tooth-bejk4rk2`, keeping the existing secrets
(`DAVINCI_CLIENT_TOKEN`, `DAVINCI_WORKER_TOKEN`, `DAVINCI_ALLOWED_HOST`).
Do not rotate tokens or upgrade the Neon plan.

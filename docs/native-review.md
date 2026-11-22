# Native owner review companion (additive)

This companion is **optional**. Execute no longer requires Touch ID, the Review
app, or this preflight command.

`grokbot-davinci-review-preflight` is a **read-only local command**, not a server or
approval API. It accepts no CLI arguments. JSON stdin is exactly
`{"files":["one.plan.json","two.plan.json"]}` (1–32 distinct private filenames).
No paths, code, operation names, policy switches, approval flags or execute data.

It requires current-user ownership and owner-only permissions on
`~/.grokbot-davinci`, its plans and edit-state directories and the existing state
file. Plans are opened no-follow and size-bounded. It uses the existing typed Plan
model and RFC8785 digest; scope remains restricted to the companion's protected
working project/timeline, with renders/exports blocked. Registered copies and
existing approval digests are queried using SQLite `mode=ro`. Live checks call
existing Editor.scope/preflight only. There is no approval insertion, execute,
schema creation/migration, service, network listener or authentication bypass.

The Swift companion calls this command both before and after native
LAContext.deviceOwnerAuthentication, verifies the exact returned canonical bytes
and private file hashes, and writes an all-or-nothing batch transaction to the
SAME existing approvals table. The Swift app has no Python/Tk/PyObjC runtime;
this command uses the connector's already-installed Python/Resolve environment.

`ApprovalStore.approve_batch` is an additive local store primitive used to specify
and test those row/transaction semantics: explicit finite distinct plan digests,
legacy batch helper (unused by execute), plain INSERT only, transaction rollback
on any conflict, no resetting expired/consumed rows. It is NOT exposed by this
command, the relay, MCP, or worker requests. Existing consume/execute checks are
unchanged. An authenticated batch authorizes only the exact enumerated digests,
not future edits, sessions, retries or dependent hypothetical future scope.

The local OS account/database remains trusted, as before. Native UI source lives
in the separate approval-app-swift repository. Do not treat mocked Python tests
as verification of Swift compilation, macOS authentication or native integration.

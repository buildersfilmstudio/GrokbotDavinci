# GrokbotDavinci

An original, **read-only first** MCP connector for DaVinci Resolve Studio on a Mac.
No Tailscale, VPN, inbound Mac port, public Resolve API, or video upload required.
The Neon Free relay is deployed; scoped native editing validation is in progress.

```text
Grok Bot -- HTTPS + CLIENT token --> hosted relay /mcp
                                      ^
                                      | outbound HTTPS polling + WORKER token
                                      |
                                   Mac worker --> official local Resolve scripting API
```

Both relay implementations use official SDK standard MCP Streamable HTTP.
The deployed Neon relay uses TypeScript/Postgres; the alternative Python relay uses SQLite. The Mac worker is a separate process and opens **no listening socket**.
Video stays on the Mac; requested project, timeline and clip names leave it.
Anyone holding the client token can request these reads while the worker is running.
This is not an official Blackmagic or Grok Bot product.

## Hosting update: v0.4 Neon Free

See [neon-relay/README.md](neon-relay/README.md) for the deployed TypeScript/Postgres
relay. The live HTTPS SDK initialization and discovery now verify all **seven tools**,
including `prepare_edit` and `execute_edit` with the same 14 typed actions as Python.
Version/project/timeline reads were live-tested through the outbound Mac worker.
Invalid/missing bearer credentials return401. Discovery is not an editing roundtrip.
The worker stays connected while DaVinci Resolve is running and stops polling when
Resolve quits. The worker tells the relay that the session has ended, so tools fail immediately with “Resolve not running” instead of waiting on a timer. A LaunchAgent starts it again when Resolve reopens. There is no session time limit. Existing connected clients may need tool discovery refreshed,
not a new endpoint.

## Implemented tools (v0.4, both relays)

Seven MCP tools: `resolve_version`, `current_project`, `current_timeline`,
`current_media_bin`, `inspect_resolve`, `prepare_edit`, and `execute_edit`.
The first five only inspect. `inspect_resolve` accepts capabilities, inventory,
audio, fusion or render domains, providing stable IDs for scoped edits.
`prepare_edit` validates and returns a command plan/digest; it does not execute.
`execute_edit` queues only that exact plan after machine `EXECUTE <digest>`
confirmation. Human approval (Touch ID, Review app, or typed APPROVE codes) is
not required. Edits still apply only to a registered working-copy timeline; the
original stays protected. Every attempt is written to a local edit log.

### Capability matrix

All rows are implemented and mock-tested. On Studio21.1 / Python3.14, native tests
in a new disposable project successfully duplicated a working timeline, added a
track, imported synthetic PNG/WAV, appended video and audio, transformed a clip,
added a marker, set/read back voice isolation and applied CDL in a local grade
version. These are API-level tests, not independent visual/audio-quality validation.

Follow-up native tests now verify a four-node Fusion composition, two scalar
keyframes, graph connections and exact Text+ text readback. Synthetic render
completed. Actual source preview was independently probed as H.264 video + AAC
audio,1920x1080, and a frame was visually inspected. A harmless marker also passed
live Neon prepare → exact Mac-local approval → remote execute → native readback.

Resolve21 can inherit hidden Audio Only preset state even when ExportVideo=True
and job metadata reports video. v0.4.1 pins an explicit installed preset before
rendering (default H.264 Master for video, Audio Only for audio), validates the
appropriate codec catalogue, and warns that output streams still need independent
verification. WAV uses actual GetAudioRenderCodecs tokens, not video codec tokens.

A synthetic2-point LUT was rejected; LUT support remains unverified. Fairlight
preset application is untested because no saved presets were present. User's saved
original was exported to a unique local backup and imported under a new project
name; violin footage was identified by its actual source path and inspected frame,
then a further working timeline was duplicated. Original media/audio unchanged.
Score transcription and synchronized highlights are **not completed**. No guessed
score was inserted. A lossless analysis-only audio render is ready for transcription.

Native methods are feature-detected; unsupported versions fail closed. This is
useful supported-API coverage, **not full GUI parity**.

| Typed action | Implemented scope / limits |
|---|---|
| `copy_timeline` | Duplicate under a new non-conflicting name, register and activate working copy |
| `track` | Add video/stereo audio track; name, enable/disable, lock/unlock |
| `append_clip` | Append current-bin media; optional explicit video-only frame/track overlay placement, root-restricted encoded MOV/MP4, matching FPS, occupied-interval refusal and exact native timing readback |
| `transform` | Clip pan, tilt, zoom, rotation, opacity; no arbitrary properties |
| `marker` | Timeline marker with name, note, color, duration |
| `title` | Insert Text+ at timecode and set text; target track/duration follow native UI selection/defaults |
| `import_media` | Explicit media files inside configured local roots, extension allowlist; no recursive browsing |
| `voice_isolation` | Audio-track state/amount, Resolve 20.1+ and available API |
| `fairlight_preset` | Apply an existing named preset, Resolve 20.2.2+ and available API |
| `cdl` | Clip/node CDL in a newly created and loaded local grade version |
| `lut` | Existing `.cube` LUT under configured roots; new local grade version |
| `fusion_build` | New clip composition, typed nodes, numeric keyframes and validated DAG connections |
| `queue_render` | Explicit installed preset and supported video/audio codec; fresh command-owned output directory under allowed root |
| `start_render` | Start only a job queued by this worker for this working timeline, once |

Fusion allowlist: Background, TextPlus, Merge, Transform, Blur, RectangleMask,
EllipseMask and MediaOut. Inputs are separately allowlisted by node type. Maximum
24 nodes / 48 edges / 128 keyframes per animated control. No Loader/Saver, scripts,
Fuses, custom/group nodes, expressions, arbitrary serialized compositions or generic
method execution. Existing compositions are not edited.

**Not implemented:** GUI-only ripple editing/transitions, broad Fairlight mixer/EQ/
plugin automation, arbitrary Fusion nodes, automatic transcription/score generation,
project deletion, replacing media, arbitrary scripting, or every color/Deliver GUI
control. Audio edits here are real clip assembly, track controls, voice isolation
and saved presets—not an invented volume/pan API. A finished violin lesson workflow
still needs explicit media/score decisions, native validation, and additional scoped
operations where required. No raw API/shell/eval/file-download escape hatch exists.

## Alternative Python/SQLite hosting: 1. Choose hosting

The following sections describe the optional Python relay, not Neon deployment.
For the deployed Free route use the Neon README above.

Use one always-on Linux container/VM with a persistent disk and managed HTTPS
termination (for example a container host or an existing VPS behind its HTTPS
ingress). The service must support streamed HTTP, maintain connections for at
least 65 seconds, and preserve the `Authorization` and `Host` headers.

Run **one replica, one Uvicorn worker**, one SQLite database and one registered Mac.
No serverless/ephemeral filesystem deployment or autoscaling. A managed database,
identity model and coordination would be needed before multi-tenant/multi-replica use.
No account, deployment, paid resources, DNS or certificates are created by this code.
Choose the host/budget with the owner before provisioning anything.

## 2. Provision distinct credentials

Generate **two independent** `secrets.token_urlsafe(32)` values using your secret
manager or local provisioning tool. Do not commit them, put them in command-line
arguments, share them in chat or use the same token for both roles.

Set relay environment through the hosting provider's secret store:

```text
DAVINCI_CLIENT_TOKEN=<client-only secret>
DAVINCI_WORKER_TOKEN=<different worker-only secret>
DAVINCI_WORKER_ID=peters-mac
DAVINCI_ALLOWED_HOSTS=resolve-relay.example.com,resolve-relay.example.com:443
DAVINCI_DB=/state/relay.sqlite3
```

Replace the example host with the **actual** relay hostname. Host values are exact,
including ports when supplied. No wildcard hosts. The HTTPS proxy must preserve
that host. Protection is configured through the SDK's public
`TransportSecuritySettings` constructor, never disabled or monkeypatched.
The app also rejects wrong Hosts and all browser Origins before dispatching requests.
A bare `GET /healthz` returns only liveness, not queue/project information.

Keep the worker secret only in an owner-readable file on the Mac (`chmod 600`).
The client token belongs in Grok Bot's custom connector **Authorization header**;
never put it in the URL. Token rotation requires updating the corresponding
endpoint config and restarting the relay/worker. There is no refresh/OAuth flow.

## 3. Run the relay

Python 3.12+:

```sh
python3 -m venv .venv
.venv/bin/pip install .
# Provide environment above using your secret manager, not copied shell history.
.venv/bin/grokbot-davinci-relay
```

The CLI binds `127.0.0.1:8000` by default for use behind a local HTTPS ingress.
`PORT` changes that port. A supplied Dockerfile binds only the **hosted relay's**
container interface on port 8000; expose it only through your managed HTTPS ingress,
not plaintext internet HTTP. Never expose a Resolve or Mac listener.

Configure ingress connection/request limits, rate limits, maximum request body
64 KiB and timeout of at least 65 seconds. Do not log Authorization headers or
request/response bodies. Encrypt storage/backups if project names are sensitive.
Only health endpoints should be unauthenticated. Don't put the service behind
browser-only SSO: MCP and worker clients use bearer headers.

The relay process defaults to owner-only new files; ensure the persistent disk is
owner-only, including pre-existing databases. SQLite contains project-read results
and hashed lease capabilities. Results are retained up to 24 hours, pruned on queue
activity; delete the local database only when deliberately resetting all receipts.
Maximum 16 active jobs / 4096 retained receipts. A full queue fails closed.

## 4. Install the worker on the Mac (separate approval required)

Use an installed package/wheel from this repository's reviewed revision; no need
to clone a repository onto the Mac. For example build a wheel on a trusted build
machine with `pip wheel --no-deps . --wheel-dir dist`, transfer the reviewed wheel,
then install it in a dedicated Python virtual environment on the Mac.

Use a maintained Python matching the Mac's architecture and supported by its
Resolve build (Python 3.14 was locally verified against Peter's Studio 21.1 in
setup work; this new adapter has **not** been run against that Mac).
Resolve Studio must be running and allow **Local** external scripting. Use
Blackmagic's installed `Developer/Scripting/README.md (or README.txt on older versions)` as the authoritative API
reference. Typical macOS environment:

```sh
export PYTHONPATH='/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules'
export RESOLVE_SCRIPT_API='/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting'
export RESOLVE_SCRIPT_LIB='/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so'
# Token file has already been provisioned securely; no secret in argv.
/path/to/venv/bin/grokbot-davinci-worker \
  --relay https://resolve-relay.example.com \
  --token-file /private/owner-only/worker-token \
  --worker-id peters-mac
```

Keep clocks synchronized (TTL verification uses wall-clock timestamps). Worker polls
once per second while idle, with 5-second backoff after transport errors. It runs under a LaunchAgent that starts the worker when DaVinci Resolve is open
and stops it when Resolve quits. You can also run the worker in the foreground
and stop it with Ctrl-C. It does not depend on or change any older Tailscale setup.

Native API calls run in a spawned child with an 8-second maximum; timed-out children
are terminated, not retried. A timed-out job is never requeued. This is deliberately
at-most-once execution: loss of a claim or completion may lose a read, but cannot
trigger a replay. Repeating an MCP read creates a fresh bounded read request.

## Local edit authorization (disabled by default)

Create an owner-only state directory on the Mac, then explicitly start the worker
with these additional flags (roots must be existing absolute local directories):

```text
--allow-edits --state /private/owner-only/resolve-approval.sqlite3
--import-root /Users/yourname/Movies/Inputs
--output-root /Users/yourname/Movies/Exports
```

The state file holds the working-copy registry and a durable edit log. Human
approval is not required.

1. Inspect stable project/timeline IDs. Prepare and execute a `copy_timeline` command first.
2. Call `execute_edit` with the exact returned `plan` and `confirmation: EXECUTE <digest>`.
   That confirmation is a machine exact-plan bind, not a person typing a code or using Touch ID.
3. Subsequent commands must target the locally registered working-copy ID. The original
   or pinned timeline cannot be edited. There is no native undo; switch back to the
   original timeline to recover. Each attempt is logged in the state database
   (`edit_log`), including failures, with the plan and result (including new
   working-copy IDs when a copy is created).

The optional Grokbot Resolve Review app and `grokbot-davinci-approve` CLI are not
part of the execute path. A stolen client token can request allowed typed edits
on registered working copies while this worker is running. Expiry, partial
failure, child termination or lost responses **never** automatically retry a
mutation. `unknown_or_partial_do_not_retry` means inspect the working copy
manually; a fresh execute of the same plan is a new change and is logged
separately. Results explicitly say `api_reported_applied` with
`independent_verification: false`; success booleans are not proof of
visual/audible correctness.

**Protection limits:** timeline duplication is not a full project backup. Shared
media-pool imports, Fairlight/native linked resources and project render settings
can affect shared project state; these operations do not rewrite source media.
Use an expendable project copy for initial testing and independently back up work.
Native Resolve plugins, fonts, presets, existing render settings and local filesystem
are trusted. No atomic rollback is promised. Canonical root validation cannot defeat
a malicious local user racing filesystem changes; secure the worker account/roots.
Output folders are fresh and existing paths are not overwritten by this code.

## 5. Connect Grok Bot (after testing and approval)

Add a custom remote MCP connector:

```text
URL: https://resolve-relay.example.com/mcp
Header name: Authorization
Header value: Bearer <CLIENT token from your secret manager>
```

Use the actual deployed URL and approve the account's add-connector confirmation.
Do not use a localhost/Mac address. Test initialization, `resolve_version`, then
`current_project` with the Mac worker running. Disconnect/stop worker when idle.
A failed/offline worker expires a request in about 20 seconds and returns an MCP
error, never a fabricated success. `/healthz` is not proof of Mac connectivity.

## Security model and constraints

- Single tenant/worker, separate constant-time-compared client/worker credentials.
  Worker credentials cannot call MCP; client credentials cannot claim jobs.
- Closed operation enum, strict fields, finite expiry, UUID job IDs, random one-use
  claim capabilities. Owner checks on claim/completion; expired work never requeues.
- Completion repeats are idempotent **only for the identical receipt** and correct
  unexpired capability. Altered, unclaimed, unknown, stale or wrong-worker receipts fail.
- TLS verified; redirects disabled for worker; HTTPS-only relay URLs. Token file
  must be owner-only. No authorization values or lease capabilities in application logs.
- Authenticated requests are still untrusted: size, operation, TTL and queue limits
  apply. Bodies are limited even without Content-Length. Ingress rate/connection
  controls are required for internet deployment; this is not a DDoS protection service.
- Relay compromise or a stolen worker token can forge read results; stolen client
  token can request allowed metadata. Mac process/user compromise is out of scope.
  No cryptographic device attestation or end-to-end encrypted job payloads.
- Read results are a snapshot, not a lock on Resolve. The user can change the
  current project while a read is queued. Edits verify current project/timeline IDs
  immediately before mutation; this is not an atomic native GUI lock.

## Tests and real-world limitations

```sh
python3 -m venv .venv
.venv/bin/pip install '.[test]'
.venv/bin/pytest -q
```

Tests include durable job receipts, wrong credentials/owners/leases, expiry and
non-requeue, duplicate/conflicting completions, queue/result limits, closed API
allowlist, wrong Host/Origin, oversized requests, read-only adapter mocks, worker
receipt-only retries, invalid/expired jobs, and a real SDK client initialize → list
tools → read → offline error through an in-process ASGI transport and mock worker.
Mutation tests additionally cover every action kind, scoped working copies, the local
edit log, denied paths/nodes/code, Fusion
keyframes/connections, audio version gates, render ownership/start-once and actual
SDK prepare → confirmation → local-approved mock edit over ASGI.
They do not require Resolve, a paid host or Tailscale.

**Deployment/native status:** the dedicated authenticated Neon HTTPS service and
bounded outbound macOS worker have been exercised together. Live Neon tool text may
still mention local approval until that function is redeployed; the Mac worker is
what enforces (or no longer enforces) the human gate. This does not imply
production-load validation or live verification of every action. Feature-specific
native results are recorded below; CI mocks are not native integration evidence.
CI covers Python 3.12/3.13/3.14; local execution is not implied for every platform.

## References

- Official Fusion scripting guide: https://documents.blackmagicdesign.com/UserManuals/Fusion8_Scripting_Guide.pdf
- Versioned community API reference (verify against installed docs): https://wheheohu.github.io/bmd_doc/ResolveAPI/21.0.4/resolve_api/Timeline
- Official Python MCP SDK: https://github.com/modelcontextprotocol/python-sdk
- Public SDK security settings: https://py.sdk.modelcontextprotocol.io/api/mcp/server/transport_security/
- Blackmagic Resolve developer resources: https://www.blackmagicdesign.com/developer/
- Authoritative version-specific scripting docs ship with Resolve under
  `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/`.

Original implementation, MIT licensed. No upstream community Resolve MCP code copied.

The installed Studio 21 scripting README could not be read through the approved
local-file access boundary during development. Public API references informed the
implementation, but exact Mac/21.1 behavior remains an explicit native test gate.

Native render-state caveat reference (observed and reproduced locally):
https://github.com/samuelgursky/davinci-resolve-mcp/issues/123

## v0.5 explicit overlay placement

`append_clip` accepts optional `record_frame` and `track_index` together. Positioned
placement is video-only, scoped to a registered working timeline, and only imports
from configured asset roots. Source video FPS must match timeline FPS; no hidden
retiming. The target interval must be unoccupied. Source `end` is exclusive on the
live-verified Resolve21.1 path. The worker independently reads back start/end and
fails consumed commands closed on any mismatch, never retrying a partial mutation.

Only encoded MOV/MP4 assets support positioned placement: Resolve21 ignored the
requested still-image duration and inserted its native default5seconds. That failure
was caught by native timing verification in the disposable project, not hidden.
Still placement is now refused before mutation; encode timed alpha-overlay video.
A24-frame24fps alpha MOV subsequently placed at exact absolute frame86640 on
track3, read back with exact24-frame duration; overlapping placement was rejected.
These are synthetic test positions, not user-original edits.

Actual violin transcription is not complete: independent Spotify Basic Pitch and
YIN/envelope analysis expose repeated-bow segmentation disagreements. No guessed
published score or unverified note sequence was inserted into original footage.

## v0.6: isolated-project original-media relink

`copy_project` requires an exact unique `.drp` backup path inside configured output
roots and a new project name. Its one-use local approval covers saving existing
source edits, exporting the backup, importing/loading a **separate project**,
verifying its edit structure and registering only that new project for relinking.
An ordinary timeline working copy does NOT authorize project-wide media relinking.

`relink_media` initially supports verified video originals only. Its exact approved
plan binds MediaPool ID, offline old path, full new path, SHA256, size and expected
frames/FPS/resolution/codec. Candidate roots are canonical allowlists; symlinks,
wrong identities/hashes/metadata and ambiguous case-insensitive basenames fail
closed. The copied project's recorded DRP must still match its SHA256.
Only `MediaPool.RelinkClips([oneItem], exactParent)` runs, followed by path/ID,
missing-list and complete bounded edit-structure readback and SaveProject.
No media is moved, deleted, replaced or rendered. Errors consume approval; never
retry an unknown/partial outcome. Backup/copy failure leaves the source intact
and the new copy unregistered. DRP includes grades; structure verification checks
clip properties and current grade versions, not opaque grade graph byte equality.

This feature is separately locally approved, not an expansion to arbitrary API
execution. Original projects are rejected even when they contain a registered
timeline copy. Both relay schemas and reviewed Mac wheel must be upgraded together.

Project-copy execution alone has a 15-second native ceiling (including backup/import/readback), clipped to its existing job expiry. Other operations retain 8 seconds; no expiry/retry/session limits are relaxed.

Native v0.6 acceptance: an approved DRP backup and distinct project import completed
through deployed standard StreamableHTTP MCP. A fingerprint-verified video relink
reduced missing files from 5 to 4 in that copy. Independent subsequent macOS API
readback confirmed the exact new path and unchanged edit-structure digest across
all 23 timelines, and rejected original-project relink ownership. The other four
offline originals were deliberately left unresolved. No video render, file move or
media deletion occurred. This is one verified video-original case, not proof that
all formats, grades or arbitrary projects have identical behavior.


## v0.8: bins and paged track reads

**Paged reads.** `inspect_resolve` accepts `domain: "inventory"` with
`track_type` + `track_index` + `offset` + `limit` (<=200) to page one track's
clips (ids included), and `media_offset`/`media_limit` for the current bin. Output
is capped (~30 KB) below the relay's 32 KB result limit; a capped page reports
`truncated` and a `next_offset` that continues without gaps.

**`domain: "bins"`** lists the Media Pool bin tree (path of names, id, item and
sub-bin counts, the current bin). Add `bin_path` (+ `offset`/`limit`) to list one
bin's items with media ids.

**`bin` edit kind** (typed, hashed and confirmed like every other edit; requires
the current timeline to be the registered working copy):

- `{"kind":"bin","action":"create","name":"Footage","parent_path":[]}` uses
  `MediaPool.AddSubFolder`. Refuses when a sibling already has that name.
- `{"kind":"bin","action":"move","dest_path":["Footage"],"media_ids":[...],
  "timeline_ids":[...],"bin_paths":[["Old"]]}` uses `MediaPool.MoveClips` for media
  items and for timelines (via the timeline's Media Pool item) and
  `MediaPool.MoveFolders` for bins.

Bins are addressed by name path below the root. Missing or ambiguous (duplicate)
names, moving a bin into itself, and moves that are no-ops are refused before any
mutation, and every move is read back. The bin code has no delete operations and
never references `DeleteClips`, `DeleteFolders` or `DeleteTimelines` (0.9.0 adds a
separate, working-copy-only `delete_clips` kind in `timeline_edits.py`).

Caveat: moving timelines with `MoveClips` is not explicitly documented by
Blackmagic; it is verified by readback and fails closed if Resolve disagrees.

## v0.9: clip-level editing on Resolve 21.1/21.2

Research basis: Blackmagic's scripting README (21.0.4) plus the 21.1.0, 21.1.1, 21.1.2
and 21.2 API additions (transcribed at wheheohu.github.io/bmd_doc) for the Studio
21.2.0.6 installed on Peter's Mac. **Everything below is tested against fakes only. The
first step after installing is `inspect_resolve domain=api_probe`, then a one-clip trial
checked with `domain=frame`.** The Resolve Python bridge hands back a callable for any
attribute name, so each new kind also checks `dir()` membership before it mutates.

All 13 new edit kinds run only on a registered working copy (never an original), are
typed/hashed/confirmed like every other edit, and read their result back.

| Kind | Native call | Readback |
| --- | --- | --- |
| `clip` | `SetClipEnabled`, `SetClipColor`/`ClearClipColor`, `SetName`, `AddFlag` | each getter |
| `delete_clips` | `Timeline.DeleteClips(items, ripple)` (<=50 ids) | ids no longer in timeline |
| `trim` | `SetLeftOffset`/`SetRightOffset` (head/tail frames, +trim / -extend) | duration, offsets |
| `move` | `Timeline.MoveItems` (start frame and/or track) | starts, track |
| `fades` | `SetFades({FadeIn, FadeOut})` frames | `GetFades` |
| `audio` | `SetProperties`: AudioVolume dB, AudioPan, AudioPitch*, Voice Isolation, Dialogue Leveler | `GetProperties` |
| `transition` | `AddTransition({type, category, position, alignment, duration})` | `GetType`, `Transition*` props |
| `speed` | `SetSpeed({Percentage, PitchCorrection, ...})` | `GetSpeed` |
| `effect` | `AddEffect` / `DeleteEffects` / `Effect.SetIsEnabled` (ids from `effects` domain) | `GetEffects` |
| `sharpen` | new Fusion comp: MediaIn -> Sharpen or UnsharpMask -> MediaOut, optional RectangleMask on `EffectMask` | inputs and links read back |
| `clip_props` | `SetProperties`: crop, flip, composite, opacity, distortion, retime/scaling/resize filter | `GetProperties` |
| `grade` | `CopyGrades` or `Graph.ApplyGradeFromDRX`, each into a fresh `GBD_` color version | node count |
| `normalize` | `Timeline.NormalizeAudioLevel` (experimental, 20 s ceiling) | AudioVolume before/after |

New read domains: `api_probe`, `effects`, `item`, `grade` (node labels/enabled/tools/LUT and
the ASC CDL per node via `GetCDL`), `frame` (`ExportFrame` to a base64 JPEG for visual
checks), `thumbnails` (`ExportThumbnails` contact sheet), plus disabled-clip flags and
track enabled/locked state in `inventory`.

Deliberately not exposed, with reasons:

- Super Scale sharpness: a Media Pool property, so it would change originals too.
- Generating DRX files: the format is opaque; applying a DRX you exported is supported.
- Polygon masks: Fusion polyline points are not settable through the scripting API.
- `DeleteGaps`, `RippleDeleteSilence`, `AnalyzeAudioLevels`, multicam, Smart Reframe,
  Magic Mask: long-running or whole-timeline ripple edits that can desync picture and
  sound or hang Resolve inside the worker's job ceiling.
- Split at a playhead: no API. Use `delete_clips` plus two `append_clip` edits with
  `start`/`end`/`record_frame`.
- Fairlight per-parameter mixing beyond the native clip audio properties, node
  creation/connection in the Color page, per-clip mono/stereo conversion.
- Waveform/audio inspection: the API cannot read samples. Render audio to WAV and analyze
  it outside Resolve.


## v0.9.2: Session ends when Resolve quits

The worker already stopped polling when DaVinci Resolve closed. It now also tells the
relay (`POST /worker/presence`) so a closed session is marked offline immediately.
Unclaimed jobs are failed with `resolve_unavailable`, and MCP reads return
“Resolve not running” without waiting 23 seconds. There is no two-hour (or any)
session time limit. The daily session budget is unchanged. The Grokbot Resolve
Connector Mac app is not in this repository; its Renew button is unused after 0.7.0.

This needs a relay deploy (`migrations/004-worker-online.sql`, then the 0.9.2 function)
and a Mac worker reinstall. Until then the worker still stops when Resolve quits; the
presence call is ignored by older relays.

## v0.9.1: Fusion comp management and a safer `sharpen`

Found live on 0.9.0: `sharpen` with `tool=UnsharpMask` set a wrong input name, failed after
creating its comp, and left a half-built comp as the clip's *active* one, silently replacing
the clip's existing color/sharpen comp. 0.9.1 fixes that and adds the tools to undo it.

- **`fusion_comp` edit kind** (31 kinds): `list`, `activate` (`LoadFusionCompByName`) and
  `delete` (`DeleteFusionCompByName`, never the last comp, optional `activate_after` to load
  a survivor first). Working copies only, name must exist, delete is read back.
- **`sharpen` input ids**: `UnsharpMask` uses `XSize` (the Size slider; Lock X/Y keeps YSize
  equal), `Gain`, `Threshold`, as in Fusion's saved `.setting` files; `Sharpen` uses `Amount`.
  The ids are also checked against the live tool's input list (`GetInputList`) before
  setting, so a wrong name fails with the list of real ids instead of a silent mismatch.
- **`sharpen` rolls back**: after the comp is created, any failure re-activates the previous
  comp, deletes the partial one and verifies the comp list equals the original. If that
  cleanup itself fails the error says exactly which part (`sharpen_failed_cleanup_incomplete`).
  Resolve has no "active comp" read, so a clip with several comps requires `restore_comp`;
  with one comp that comp is restored. Success reports `replaces_active` and
  `kept_compositions`: the new comp does not contain nodes of earlier comps.
- **`fusion` read** also returns `comp_names`, `comp_count` and `active_comp: null` with a note
  (the API cannot report the active comp).

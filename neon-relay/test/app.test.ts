import { test } from "node:test";
import assert from "node:assert/strict";
import { createApp } from "../src/app.js";
import type { Store } from "../src/store.js";
const cfg = {
  clientToken: "c".repeat(40),
  workerToken: "w".repeat(40),
  host: "test.example",
  workerId: "peters-mac",
};
const req = (path: string, token = cfg.clientToken, body: any = {}) =>
  new Request("https://test.example" + path, {
    method: "POST",
    headers: {
      Authorization: "Bearer " + token,
      "Content-Type": "application/json",
      Accept: "application/json, text/event-stream",
    },
    body: JSON.stringify(body),
  });
test("unauthenticated/wrong host/origin cannot reach DB or parse body", async () => {
  const store = new Proxy(
    {},
    {
      get() {
        throw Error("DB must not be used");
      },
    },
  ) as Store;
  const app = createApp(store, cfg);
  assert.equal((await app.fetch(req("/mcp", "wrong"))).status, 401);
  assert.equal((await app.fetch(req("/worker/claim"))).status, 401);
  assert.equal(
    (
      await app.fetch(
        new Request("https://wrong.example/mcp", {
          headers: { Authorization: "Bearer " + cfg.clientToken },
        }),
      )
    ).status,
    421,
  );
  const r = req("/mcp");
  r.headers.set("Origin", "https://evil.example");
  assert.equal((await app.fetch(r)).status, 403);
});
test("worker routes require the worker token and do not use a session header", async () => {
  const store = new Proxy(
    {},
    {
      get() {
        throw Error("DB must not be used");
      },
    },
  ) as Store;
  const app = createApp(store, cfg);
  assert.equal(
    (await app.fetch(req("/worker/claim", cfg.clientToken, { worker_id: "peters-mac" }))).status,
    401,
  );
  let claimed = 0;
  const live = createApp(
    { claim: async () => { claimed++; return null; } } as unknown as Store,
    cfg,
  );
  const r = await live.fetch(req("/worker/claim", cfg.workerToken, { worker_id: "peters-mac" }));
  assert.equal(r.status, 200);
  assert.equal(claimed, 1);
});
test("SDK initialization and read-only tools list, durable quota", async () => {
  let calls = 0;
  const app = createApp(
    {
      clientBudget: async () => {
        calls++;
      },
    } as Store,
    cfg,
  );
  const init = await app.fetch(
    req("/mcp", cfg.clientToken, {
      jsonrpc: "2.0",
      id: 1,
      method: "initialize",
      params: {
        protocolVersion: "2025-03-26",
        capabilities: {},
        clientInfo: { name: "test", version: "1" },
      },
    }),
  );
  assert.equal(init.status, 200);
  const listed = await app.fetch(
    req("/mcp", cfg.clientToken, {
      jsonrpc: "2.0",
      id: 2,
      method: "tools/list",
    }),
  );
  const data: any = await listed.json();
  assert.equal(data.result.tools.length, 7);
  assert.equal(calls, 2);
  assert.ok(data.result.tools.some((t: any) => t.name === "execute_edit"));
});
test("SDK tool returns actual worker result and errors honestly", async () => {
  let ops: string[] = [];
  const app = createApp(
    {
      clientBudget: async () => {},
      enqueue: async (op: string) => {
        ops.push(op);
        return "job";
      },
      result: async () => ({ ok: true, result: { version: "21" } }),
    } as unknown as Store,
    cfg,
  );
  const r = await app.fetch(
    req("/mcp", cfg.clientToken, {
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: { name: "resolve_version", arguments: {} },
    }),
  );
  const v: any = await r.json();
  assert.deepEqual(ops, ["version"]);
  assert.equal(JSON.parse(v.result.content[0].text).version, "21");
});
test("legacy owner session endpoint still works but is not required to claim", async () => {
  let claims = 0;
  const app = createApp(
    {
      session: async () => ({
        id: "12345678-1234-4234-8234-123456789abc",
        expires_at: Date.now() / 1000 + 100,
      }),
      claim: async () => {
        claims++;
        return null;
      },
    } as unknown as Store,
    cfg,
  );
  const grant: any = await (await app.fetch(req("/owner/session"))).json();
  assert.ok(grant.session);
  assert.equal((await app.fetch(req("/worker/claim", cfg.workerToken, { worker_id: "peters-mac" }))).status, 200);
  assert.equal(claims, 1);
  // A stale session header must not block a token-authenticated worker.
  const stale = req("/worker/claim", cfg.workerToken, { worker_id: "peters-mac" });
  stale.headers.set("x-worker-session", "invalid");
  assert.equal((await app.fetch(stale)).status, 200);
  assert.equal(claims, 2);
});

test("Python and Node RFC8785 digests agree for defaults, decimals and Unicode", async () => {
  const { readFile } = await import("node:fs/promises");
  const { default: canonicalize } = await import("canonicalize");
  const { hash } = await import("../src/store.js");
  const fixtures = JSON.parse(
    await readFile(
      new URL("./canonical-fixtures.json", import.meta.url),
      "utf8",
    ),
  );
  for (const f of fixtures) assert.equal(hash(canonicalize(f.plan)!), f.digest);
});

test("prepare_edit accepts every 0.9.x kind and rejects script-shaped junk", async () => {
  const seen: any[] = [];
  const app = createApp(
    {
      clientBudget: async () => {},
      enqueue: async (_op: string, payload: any) => {
        seen.push(payload);
        return "job";
      },
      result: async () => ({ ok: true, result: { plan: {}, digest: "x" } }),
    } as unknown as Store,
    cfg,
  );
  const call = async (action: any) => {
    const r = await app.fetch(
      req("/mcp", cfg.clientToken, {
        jsonrpc: "2.0",
        id: 1,
        method: "tools/call",
        params: {
          name: "prepare_edit",
          arguments: { project_id: "p", timeline_id: "t", action },
        },
      }),
    );
    return (await r.json()) as any;
  };
  const good = [
    { kind: "clip", clip_id: "a", enabled: false, color: "Teal" },
    { kind: "delete_clips", clip_ids: ["a", "b"], ripple: true },
    { kind: "trim", clip_id: "a", head_frames: 4, tail_frames: -2 },
    { kind: "move", clip_ids: ["a"], start_frame: 100 },
    { kind: "fades", clip_id: "a", fade_in: 6, fade_out: 6 },
    { kind: "audio", clip_id: "a", volume_db: -3.5, pan: 0 },
    { kind: "transition", clip_id: "a", type: "Cross Dissolve", position: "end", duration: 12 },
    { kind: "speed", clip_id: "a", percentage: 50 },
    { kind: "effect", clip_id: "a", action: "add", category: "ofx", effect_id: "x" },
    { kind: "sharpen", clip_id: "a", tool: "UnsharpMask", mask: { center_x: 0.5, center_y: 0.5, width: 0.4, height: 0.4 } },
    { kind: "sharpen", clip_id: "a", restore_comp: "Composition 1" },
    { kind: "fusion_comp", clip_id: "a", action: "list" },
    { kind: "fusion_comp", clip_id: "a", action: "activate", name: "Composition 1" },
    { kind: "fusion_comp", clip_id: "a", action: "delete", name: "Composition 2", activate_after: "Composition 1" },
    { kind: "clip_props", clip_id: "a", resize_filter: 1 },
    { kind: "grade", action: "copy", source_clip_id: "a", clip_ids: ["b"] },
    { kind: "normalize", clip_ids: ["a"], mode: "Sample Peak Program" },
  ];
  for (const action of good) {
    const r = await call(action);
    assert.ok(!r.result?.isError && !r.error, JSON.stringify(action) + JSON.stringify(r));
  }
  const n = seen.length;
  for (const bad of [
    { kind: "delete_clips", clip_ids: [] },
    { kind: "fades", clip_id: "a", fade_in: -1 },
    { kind: "audio", clip_id: "a", volume_db: 99 },
    { kind: "speed", clip_id: "a", percentage: 99999 },
    { kind: "sharpen", clip_id: "a", tool: "Blur" },
    { kind: "fusion_comp", clip_id: "a", action: "rename", name: "x" },
    { kind: "fusion_comp", clip_id: "a", action: "delete", name: "a", activate_after: "a", extra: 1 },
    { kind: "script", code: "os.system('x')" },
  ]) {
    const r: any = await call(bad);
    assert.ok(r.error || r.result?.isError, JSON.stringify(bad));
  }
  assert.equal(seen.length, n);
});

test("typed prepare and exact-confirm execute preserve plan and failure status", async () => {
  const { readFile } = await import("node:fs/promises");
  const fixtures = JSON.parse(
    await readFile(
      new URL("./canonical-fixtures.json", import.meta.url),
      "utf8",
    ),
  );
  const f = fixtures[0];
  let jobs: any[] = [];
  const app = createApp(
    {
      clientBudget: async () => {},
      enqueue: async (op: string, payload: object) => {
        jobs.push({ op, payload });
        return "job";
      },
      result: async () => ({
        ok: true,
        result: {
          plan: f.plan,
          digest: f.digest,
          requires_local_approval: false,
        },
      }),
    } as unknown as Store,
    cfg,
  );
  const call = async (name: string, args: object) => {
    const r = await app.fetch(
      req("/mcp", cfg.clientToken, {
        jsonrpc: "2.0",
        id: 1,
        method: "tools/call",
        params: { name, arguments: args },
      }),
    );
    return ((await r.json()) as any).result;
  };
  const prepared = await call("prepare_edit", {
    project_id: "p",
    timeline_id: "t",
    action: { kind: "transform", clip_id: "clip1", pan: 0.0000001 },
  });
  assert.equal(prepared.isError, undefined);
  assert.equal(jobs[0].op, "prepare");
  assert.equal(
    (await call("execute_edit", { plan: f.plan, confirmation: "yes" })).isError,
    true,
  );
  assert.equal(jobs.length, 1);
  await call("execute_edit", {
    plan: f.plan,
    confirmation: "EXECUTE " + f.digest,
  });
  assert.equal(jobs[1].op, "edit");
  assert.deepEqual(jobs[1].payload, f.plan);
  const changed = structuredClone(f.plan);
  changed.timeline_id = "other";
  assert.equal(
    (
      await call("execute_edit", {
        plan: changed,
        confirmation: "EXECUTE " + f.digest,
      })
    ).isError,
    true,
  );
  assert.equal(jobs.length, 2);
  assert.equal(
    (
      await call("prepare_edit", {
        project_id: "p",
        timeline_id: "t",
        action: { kind: "eval", code: "bad" },
      })
    ).isError,
    true,
  );
  assert.equal(jobs.length, 2);
});


test("rapid authorized worker restart is retryable429", async () => {
  const app = createApp({claim:async()=>{throw Error("poll_too_fast")}} as unknown as Store,cfg);
  const request=req("/worker/claim",cfg.workerToken,{worker_id:"peters-mac"});
  const response=await app.fetch(request);assert.equal(response.status,429);
  assert.equal(response.headers.get("Retry-After"),"5");
});

test("owner session daily cap returns 429 daily_session_budget_exhausted", async () => {
  const cfg = { clientToken: "c".repeat(48), workerToken: "w".repeat(48), host: "relay.example", workerId: "peters-mac" };
  const store: any = { session: async () => { throw Error("daily_session_budget_exhausted"); } };
  const app = createApp(store, cfg);
  const r = await app.fetch(new Request("https://relay.example/owner/session", { method: "POST", headers: { authorization: "Bearer " + cfg.clientToken }, body: "{}" }));
  assert.equal(r.status, 429);
  assert.match(await r.text(), /daily_session_budget_exhausted/);
  const bad = await app.fetch(new Request("https://relay.example/owner/session", { method: "POST", headers: { authorization: "Bearer " + cfg.workerToken }, body: "{}" }));
  assert.equal(bad.status, 401);
});

test("read tool errors report the real cause instead of a mutation message", async () => {
  const { toolErrorText } = await import("../src/app.js");
  assert.equal(toolErrorText("resolve_unavailable", "resolve_version"), "Resolve not running");
  assert.equal(toolErrorText("worker_offline_or_timeout", "current_project"), "worker offline");
  assert.match(toolErrorText("resolve_unavailable", "execute_edit"), /Resolve not running/);
  assert.match(toolErrorText("resolve_unavailable", "execute_edit"), /mutation may be partial/);
  const app = createApp(
    {
      clientBudget: async () => {},
      enqueue: async () => "job",
      result: async () => ({ ok: false, result: { error: "resolve_unavailable" } }),
    } as unknown as Store,
    cfg,
  );
  const r = await app.fetch(
    req("/mcp", cfg.clientToken, {
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: { name: "current_project", arguments: {} },
    }),
  );
  const body: any = await r.json();
  assert.equal(body.result.isError, true);
  assert.equal(body.result.content[0].text, "Resolve not running");
  assert.doesNotMatch(body.result.content[0].text, /mutation may be partial/);
});

test("inspect_resolve passes track paging and bins args to the worker, rejects junk", async () => {
  const seen: any[] = [];
  const app = createApp(
    {
      clientBudget: async () => {},
      enqueue: async (_op: string, payload: any) => {
        seen.push(payload);
        return "job";
      },
      result: async () => ({ ok: true, result: { ok: 1 } }),
    } as unknown as Store,
    cfg,
  );
  const call = async (args: any) => {
    const r = await app.fetch(
      req("/mcp", cfg.clientToken, {
        jsonrpc: "2.0",
        id: 1,
        method: "tools/call",
        params: { name: "inspect_resolve", arguments: args },
      }),
    );
    return (await r.json()) as any;
  };
  const paged = {
    domain: "inventory",
    track_type: "video",
    track_index: 1,
    offset: 50,
    limit: 200,
    media_offset: 100,
    media_limit: 200,
  };
  assert.ok(!(await call(paged)).result.isError);
  assert.deepEqual(seen.at(-1), paged);
  const bins = { domain: "bins", bin_path: ["Footage", "Cam A"], offset: 0, limit: 50 };
  assert.ok(!(await call(bins)).result.isError);
  assert.deepEqual(seen.at(-1), bins);
  for (const good of [
    { domain: "frame", frame: 120, clip_id: "abc", max_dimension: 640, quality: 60, roi: [0.1, 0.2, 0.5, 0.5] },
    { domain: "thumbnails", frames: [0, 10, 20] },
    { domain: "item", clip_id: "abc" },
    { domain: "grade", clip_id: "abc" },
    { domain: "effects", query: "sharp", media_type: "audio" },
    { domain: "api_probe" },
  ]) {
    assert.ok(!(await call(good)).result.isError, JSON.stringify(good));
    assert.deepEqual(seen.at(-1), good);
  }
  const n = seen.length;
  for (const bad of [
    { domain: "frame", frame: 1, max_dimension: 5000 },
    { domain: "thumbnails", frames: Array.from({ length: 17 }, (_, i) => i) },
    { domain: "effects", media_type: "photo" },
    { domain: "api_probe", roi: [0, 0, 1] },
    { domain: "inventory", limit: 201 },
    { domain: "inventory", track_type: "video" },
    { domain: "bins", bin_path: ["a/b"] },
    { domain: "bins", extra: 1 },
  ]) {
    const r: any = await call(bad);
    assert.ok(r.error || r.result?.isError, JSON.stringify(bad));
  }
  assert.equal(seen.length, n);
});

test("worker presence requires the worker token and fail-fasts MCP reads when Resolve is closed", async () => {
  let online: boolean | null = null;
  let enqueued = 0;
  const app = createApp(
    {
      setOnline: async (_id: string, value: boolean) => {
        online = value;
      },
      isExplicitlyOffline: async () => online === false,
      clientBudget: async () => {},
      enqueue: async () => {
        enqueued++;
        return "job";
      },
      result: async () => null,
    } as unknown as Store,
    cfg,
  );
  assert.equal(
    (
      await app.fetch(
        req("/worker/presence", cfg.clientToken, {
          worker_id: "peters-mac",
          online: false,
        }),
      )
    ).status,
    401,
  );
  const off = await app.fetch(
    req("/worker/presence", cfg.workerToken, {
      worker_id: "peters-mac",
      online: false,
    }),
  );
  assert.equal(off.status, 200);
  const r = await app.fetch(
    req("/mcp", cfg.clientToken, {
      jsonrpc: "2.0",
      id: 1,
      method: "tools/call",
      params: { name: "current_project", arguments: {} },
    }),
  );
  const body: any = await r.json();
  assert.equal(body.result.isError, true);
  assert.equal(body.result.content[0].text, "Resolve not running");
  assert.equal(enqueued, 0);
});

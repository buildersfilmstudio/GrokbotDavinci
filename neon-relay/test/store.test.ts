import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { PGlite } from "@electric-sql/pglite";
import { Store, LEGACY_SESSION_NO_EXPIRY } from "../src/store.js";
import type { Pool } from "pg";
test("Postgres queue leases, expiry, completion replay, durable budget and sessions", async () => {
  const db = new PGlite();
  await db.exec(
    await readFile(new URL("../schema.sql", import.meta.url), "utf8"),
  );
  const query = async (sql: string, args: any[] = []) => {
    if (sql.includes("pg_advisory_xact_lock")) return { rows: [], rowCount: 1 };
    const r = await db.query(sql, args);
    return { ...r, rowCount: r.affectedRows ?? r.rows.length };
  };
  const store = new Store({
    query,
    connect: async () => ({ query, release() {} }),
  } as unknown as Pool);
  await store.clientBudget();
  const id = await store.enqueue("version", {});
  assert.equal(await store.result(id), null);
  const j = await store.claim("peters-mac");
  assert.equal(j.id, id);
  assert.equal(j.operation, "version");
  await assert.rejects(store.claim("peters-mac"), /poll_too_fast/);
  await assert.rejects(store.complete(id, "wrong", true, {}), /invalid/);
  assert.equal(
    await store.complete(id, j.lease, true, { version: "21" }),
    "completed",
  );
  assert.equal(
    await store.complete(id, j.lease, true, { version: "21" }),
    "duplicate",
  );
  await assert.rejects(
    store.complete(id, j.lease, true, { version: "22" }),
    /conflicting/,
  );
  assert.deepEqual(await store.result(id), {
    ok: true,
    result: { version: "21" },
  });
  await db.query("UPDATE gbd_jobs SET expires_at=0 WHERE id=$1", [id]);
  await assert.rejects(
    store.complete(id, j.lease, true, { version: "21" }),
    /expired/,
  );
  await assert.rejects(store.result(id), /expired/);
  const granted = await store.session();
  assert.equal(Number(granted.expires_at), LEGACY_SESSION_NO_EXPIRY);
  for (let i = 1; i < 6; i++) await store.session();
  await assert.rejects(store.session(), /budget/);
  await db.query("UPDATE gbd_budget SET client_calls=100000");
  await assert.rejects(store.clientBudget(), /budget/);
  await db.close();
});

test("worker presence is not time-limited and closing Resolve fails unclaimed jobs", async () => {
  const db = new PGlite();
  await db.exec(
    await readFile(new URL("../schema.sql", import.meta.url), "utf8"),
  );
  const query = async (sql: string, args: any[] = []) => {
    if (sql.includes("pg_advisory_xact_lock")) return { rows: [], rowCount: 1 };
    const r = await db.query(sql, args);
    return { ...r, rowCount: r.affectedRows ?? r.rows.length };
  };
  const store = new Store({
    query,
    connect: async () => ({ query, release() {} }),
  } as unknown as Pool);
  assert.equal(await store.isExplicitlyOffline("peters-mac"), false);
  await store.setOnline("peters-mac", true);
  assert.equal(await store.isExplicitlyOffline("peters-mac"), false);
  const id = await store.enqueue("version", {});
  await store.setOnline("peters-mac", false);
  assert.equal(await store.isExplicitlyOffline("peters-mac"), true);
  assert.deepEqual(await store.result(id), {
    ok: false,
    result: { error: "resolve_unavailable" },
  });
  assert.equal(await store.claim("peters-mac"), null);
  await db.close();
});

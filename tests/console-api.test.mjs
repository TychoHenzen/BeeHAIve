import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { api } from "../beehaiive/web/console/api.js";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

// Answers every request with this status and body, and keeps what was asked.
function answer(status, body) {
  const asked = [];
  globalThis.fetch = async (url) => {
    asked.push(url);
    return new Response(typeof body === "string" ? body : JSON.stringify(body), { status });
  };
  return asked;
}

const failure = (call) => call().then(() => assert.fail("the request should fail"), (error) => error);

test("an error from BeeHAIve's own routes reads once, not twice", async () => {
  answer(500, { detail: "Index busy" });
  const error = await failure(() => api.sessionAgent("s", "a"));
  assert.equal(error.status, 500);
  assert.equal(error.message, "Index busy");
  assert.equal(error.detail, "");
});

test("an error that says more in its detail shows both", async () => {
  answer(409, { error: "Changed on disk", detail: "Someone saved it after you opened it." });
  const error = await failure(() => api.sessionAgent("s", "a"));
  assert.equal(error.message, "Changed on disk\n\nSomeone saved it after you opened it.");
  assert.equal(error.detail, "Someone saved it after you opened it.");
});

test("a body FastAPI refuses reads as its first message, not as an object", async () => {
  answer(422, { detail: [{ loc: ["body", "content"], msg: "Value error, The draft is too big." }] });
  const error = await failure(() => api.saveWorkflow("build", "x", "0"));
  assert.equal(error.message, "Value error, The draft is too big.");
  assert.equal(error.detail, "");
});

test("an error body that is not JSON still names what failed", async () => {
  answer(502, "");
  assert.equal((await failure(() => api.sessionAgent("s", "a"))).message, "Request failed (502)");
  answer(502, "Bad gateway");
  assert.equal((await failure(() => api.sessionAgent("s", "a"))).message, "Bad gateway");
});

test("a workflow definition is asked for by name in the project's folder", async () => {
  const asked = answer(200, { workflow: { name: "pbi step" } });
  assert.deepEqual(await api.workflow("pbi step", "C:/repo"), { workflow: { name: "pbi step" } });
  assert.deepEqual(asked, ["/archon/api/workflows/pbi%20step?cwd=C%3A%2Frepo"]);
});

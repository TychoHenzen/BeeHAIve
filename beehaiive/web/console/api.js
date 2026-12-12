// How the console talks to its server. /archon/api/* is Archon's own API passed
// through BeeHAIve; /api/archon/* is what BeeHAIve adds through the Archon CLI;
// /api/sessions/* is BeeHAIve's reading of Claude Code's transcripts; /api/pace
// is how the weekly pace gate hook holds Claude Code now.
// Every request that changes something carries X-BeeHAIve, which the server
// requires so another site cannot make the browser act here.

export class ApiError extends Error {
  // data: the parsed error body, for a page that reads more than its message.
  constructor(status, message, detail, data = null) {
    super(detail ? `${message}\n\n${detail}` : message);
    this.status = status;
    this.detail = detail;
    this.data = data;
  }
}

async function request(url, { method = "GET", body } = {}) {
  const headers = { Accept: "application/json" };
  if (method !== "GET") headers["X-BeeHAIve"] = "1";
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    credentials: "same-origin",
  });
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    // FastAPI refuses a malformed body with detail as a list of {loc, msg}.
    const refused = Array.isArray(data?.detail) ? data.detail.map((d) => d?.msg).filter(Boolean)[0] : undefined;
    const message = String(
      data?.error ?? refused ?? data?.detail ?? (text.slice(0, 200) || `Request failed (${response.status})`),
    );
    // BeeHAIve's own routes put their whole error in detail, so detail is
    // added below the message only when it says something more.
    const detail = typeof data?.detail === "string" && data.detail !== message ? data.detail : "";
    throw new ApiError(response.status, message, detail, data);
  }
  return data;
}

const enc = encodeURIComponent;
const archon = (path) => `/archon/api${path}`;

function query(params) {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") qs.set(key, String(value));
  }
  const text = qs.toString();
  return text ? `?${text}` : "";
}

export const api = {
  health: () => request(archon("/health")),
  runs: (params = {}) => request(archon(`/dashboard/runs${query(params)}`)),
  run: (id) => request(archon(`/workflows/runs/${enc(id)}`)),
  artifacts: (id) => request(archon(`/runs/${enc(id)}/artifacts`)),
  artifactUrl: (id, path) => archon(`/artifacts/${enc(id)}/${path.split("/").map(enc).join("/")}`),
  // One node's model session, all of it or what follows `after` ({ attemptId, seq }).
  providerEvents: (id, step, after = null) =>
    request(
      archon(
        `/workflows/runs/${enc(id)}/provider-events` +
          `${query({ step, attemptId: after?.attemptId, afterSeq: after?.seq })}`,
      ),
    ),
  attention: () => request(archon("/runs/attention?all=true")),
  projects: () => request(archon("/codebases")),
  workflows: (cwd) => request(archon(`/workflows${query({ cwd })}`)),
  // One workflow's definition, as the project at cwd has it.
  workflow: (name, cwd) => request(archon(`/workflows/${enc(name)}${query({ cwd })}`)),
  // One agent of a Claude Code session, with its steps; the session's own id
  // names its main thread.
  sessionAgent: (session, agent) => request(`/api/sessions/${enc(session)}/agents/${enc(agent)}`),
  cancel: (id) => request(archon(`/workflows/runs/${enc(id)}/cancel`), { method: "POST" }),
  resume: (id) => request(archon(`/workflows/runs/${enc(id)}/resume`), { method: "POST" }),
  abandon: (id) => request(archon(`/workflows/runs/${enc(id)}/abandon`), { method: "POST" }),
  respond: (id, body) => request(archon(`/workflows/runs/${enc(id)}/respond`), { method: "POST", body }),
  answer: (id, body) => request(archon(`/workflows/runs/${enc(id)}/answer`), { method: "POST", body }),
  // An attention queue item, answered by its ref (body from itemAnswerBody).
  answerItem: (body) => request(archon("/attention/answer"), { method: "POST", body }),
  async startRun({ projectId, workflow, message, inputs }) {
    const conversation = await request(archon("/conversations"), { method: "POST", body: { codebaseId: projectId } });
    const body = { conversationId: conversation.conversationId, message };
    if (inputs && Object.keys(inputs).length > 0) body.inputs = inputs;
    return request(archon(`/workflows/${enc(workflow)}/run`), { method: "POST", body });
  },

  // What each run did (idle check, work, failure), read from its terminal record.
  outcomes: (ids) => request(`/api/archon/runs/outcomes${query({ ids: ids.join(",") })}`),
  settings: () => request("/api/archon/settings"),
  identity: () => request("/api/archon/identity"),
  bindings: () => request("/api/archon/triggers/bindings"),
  createBinding: (form) => request("/api/archon/triggers/bindings", { method: "POST", body: form }),
  // Everything but the name and run-as user, which an edit keeps.
  updateBinding: (name, changes) =>
    request(`/api/archon/triggers/bindings/${enc(name)}`, { method: "PUT", body: changes }),
  deleteBinding: (name) => request(`/api/archon/triggers/bindings/${enc(name)}`, { method: "DELETE" }),
  fire: (name) => request(`/api/archon/triggers/bindings/${enc(name)}/fire`, { method: "POST" }),
  // How each binding's newest fire went, read from its receipt: the listing
  // says "matched" even for a fire Archon then refused.
  triggerHealth: () => request("/api/archon/triggers/health"),
  receipts: (limit = 50) => request(`/api/archon/triggers/receipts${query({ limit })}`),
  receipt: (id) => request(`/api/archon/triggers/receipts/${enc(id)}`),
  schedules: () => request("/api/archon/triggers/schedules"),
  installSchedule: (name) => request(`/api/archon/triggers/bindings/${enc(name)}/schedule`, { method: "PUT" }),
  removeSchedule: (name) => request(`/api/archon/triggers/bindings/${enc(name)}/schedule`, { method: "DELETE" }),
  // On resumes each disabled task and creates each missing one; off disables
  // them. While triggers are paused only off is allowed, and it takes the
  // bindings out of the pause.
  switchSchedules: (names, enabled) => {
    const body = { names, enabled };
    return request("/api/archon/triggers/schedules", { method: "PUT", body });
  },
  // A pause for a safe restart: { paused, names, since }. Pause disables every
  // Archon- task that is on and records which; Resume turns on only those.
  pauseStatus: () => request("/api/archon/triggers/pause"),
  pauseTriggers: () => request("/api/archon/triggers/pause", { method: "POST" }),
  resumeTriggers: () => request("/api/archon/triggers/resume", { method: "POST" }),
  // { supported, host, pids }: which archon processes are alive on this machine.
  archonProcesses: () => request("/api/archon/triggers/processes"),
  // The repositories a pbi queue serves, with the last reading of `repository`
  // if one is under five minutes old. Only the POST reads again.
  workflowLibrary: () => request("/api/archon/workflows"),
  workflowMap: (name) => request(`/api/archon/workflows/${enc(name)}`),
  // Starts `archon validate`, so it is a POST; a 409 means another check is still running.
  workflowCheck: (name) => request(`/api/archon/workflows/${enc(name)}/check`, { method: "POST" }),
  // The map a draft of the workflow's file would have. It only reads; the draft is too long for a URL.
  workflowPreview: (name, content) =>
    request(`/api/archon/workflows/${enc(name)}/preview`, { method: "POST", body: { content } }),
  // Archon's check of a draft, run in a copy of the workflow's pack.
  workflowCheckDraft: (name, content) =>
    request(`/api/archon/workflows/${enc(name)}/check-draft`, { method: "POST", body: { content } }),
  // Saves a draft once Archon accepts it: 422 with Archon's issues when it does
  // not, 409 with the file's hash when the file changed since baseHash.
  saveWorkflow: (name, content, baseHash) =>
    request(`/api/archon/workflows/${enc(name)}`, { method: "PUT", body: { content, baseHash } }),
  // Starts Claude on a change to the workflow from `content`; it runs on after
  // the request, so workflowProposal reports how it stands.
  proposeWorkflow: (name, instruction, content) =>
    request(`/api/archon/workflows/${enc(name)}/proposal`, { method: "POST", body: { instruction, content } }),
  workflowProposal: (name) => request(`/api/archon/workflows/${enc(name)}/proposal`),
  // Stops Claude if it is still working, or forgets its finished proposal.
  dropProposal: (name) => request(`/api/archon/workflows/${enc(name)}/proposal`, { method: "DELETE" }),
  pipeline: (repository) => request(`/api/archon/pipeline${query({ repository })}`),
  readPipeline: (repository) => request("/api/archon/pipeline", { method: "POST", body: { repository } }),

  // The Config page. A file is a source id and a path inside it; a save names
  // the hash it started from (null to create), and a 409 carries the current one.
  configTab: (tab) => request(`/api/config/tabs/${enc(tab)}`),
  configFile: (source, path) => request(`/api/config/file${query({ source, path })}`),
  saveConfigFile: ({ source, path, content, baseHash }) =>
    request("/api/config/file", { method: "PUT", body: { source, path, content, baseHash } }),
  deleteConfigFile: (source, path, hash) =>
    request(`/api/config/file${query({ source, path, hash })}`, { method: "DELETE" }),
  switchPlugin: (plugin, enabled) =>
    request(`/api/config/plugins/${enc(plugin)}`, { method: "PUT", body: { enabled } }),

  // { gate, recent }: what pace_gate.py --status --json says now, and how much
  // its holds of the last half hour slowed the work between them.
  pace: () => request("/api/pace"),

  // When each Archon repository project's issues were opened and closed.
  burnup: () => request("/api/burnup"),
};

// One shared EventSource on Archon's dashboard stream. Its frames only say that a
// run changed: the same transition can arrive twice and a stale one can arrive
// late, so pages refetch what they show instead of trusting the payloads.
const CHANGE_TYPES = new Set(["workflow_status", "dag_node"]);

export function liveFeed(onState) {
  const listeners = new Set();
  const changed = new Set();
  let timer = null;
  const source = new EventSource(archon("/stream/__dashboard__"));
  source.onopen = () => onState("live");
  source.onmessage = (event) => {
    let frame = null;
    try {
      frame = JSON.parse(event.data);
    } catch {
      return;
    }
    if (!CHANGE_TYPES.has(frame?.type)) return;
    if (typeof frame.runId === "string") changed.add(frame.runId);
    clearTimeout(timer);
    timer = setTimeout(() => {
      const runIds = [...changed];
      changed.clear();
      listeners.forEach((fn) => fn(runIds));
    }, 400);
  };
  source.onerror = () => onState(source.readyState === EventSource.CLOSED ? "offline" : "reconnecting");
  return {
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
  };
}

"use strict";

const KEY = "pras_token";
let token = sessionStorage.getItem(KEY) || "";
let lastEventId = 0;
let timer = null;

const $ = (id) => document.getElementById(id);
const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
  );

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      Authorization: "Bearer " + token,
      ...(options.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (response.status === 401) {
    logout();
    throw new Error("unauthorized");
  }
  if (!response.ok) {
    let reason = response.statusText;
    try {
      reason = (await response.json()).error || reason;
    } catch (_) {
      /* la raison reste le statut HTTP */
    }
    throw new Error(reason || "Erreur " + response.status);
  }
  return response;
}

async function action(method, path, body) {
  try {
    await api(path, { method, body: body ? JSON.stringify(body) : undefined });
    await refresh();
  } catch (error) {
    if (error.message !== "unauthorized") alert("Échec : " + error.message);
  }
}

function sessionRow(session) {
  const buttons = [
    ["Réseau", `showNetwork('${session.agent_id}')`],
    ["Audit", `op('${session.agent_id}','audit')`],
    ["Capture", `op('${session.agent_id}','screenshot')`],
    ["Photo", `op('${session.agent_id}','photo')`],
    ["Diagnostic", `askDiagnostic('${session.agent_id}')`],
    ["Recherche", `askSearch('${session.agent_id}')`],
    ["Envoi", `askPush('${session.agent_id}')`],
    ["Images", `showImages('${session.agent_id}')`],
  ]
    .map(([label, call]) => `<button class="ghost" onclick="${call}">${label}</button>`)
    .join("");
  return `<tr>
    <td>${esc(session.agent_id)}</td><td>${esc(session.hostname)}</td>
    <td>${esc(session.platform)}</td><td>${esc(session.address)}</td>
    <td>${esc(session.status)}</td>
    <td><div class="actions">${buttons}</div></td></tr>`;
}

function requestRow(request) {
  const pending = request.status === "Pending";
  const actions = pending
    ? `<button onclick="decide('${request.request_id}',true)">Approuver</button>
       <button class="danger" onclick="decide('${request.request_id}',false)">Refuser</button>`
    : "";
  return `<tr>
    <td>${esc(request.agent_id)}</td><td>${esc(request.filename)}</td>
    <td>${request.size}</td><td><span class="pill">${esc(request.status)}</span></td>
    <td><div class="actions">${actions}</div></td></tr>`;
}

function permissionRow(grant) {
  return `<tr>
    <td>${esc(grant.agent_id)}</td><td>${esc(grant.permission)}</td>
    <td>${esc(grant.operation_id || "—")}</td>
    <td>${grant.single_use ? "unique" : "réutilisable"}</td>
    <td>${grant.remaining_seconds} s</td>
    <td><button class="danger" onclick="revoke('${grant.grant_id}')">Révoquer</button></td>
  </tr>`;
}

function fill(id, rows) {
  $(id).querySelector("tbody").innerHTML = rows.join("");
  $(id + "-empty").hidden = rows.length > 0;
}

function renderEvents(events) {
  const list = $("events");
  for (const event of events) {
    lastEventId = Math.max(lastEventId, event.id);
    const line = document.createElement("li");
    line.className = "lvl-" + event.level;
    line.innerHTML = `<time>${esc(event.time.slice(11, 19))}</time>${esc(event.text)}`;
    list.prepend(line);
  }
  while (list.children.length > 200) list.lastChild.remove();
}

async function refresh() {
  const state = await (await api("/api/state?since=" + lastEventId)).json();
  fill("sessions", state.sessions.map(sessionRow));
  fill("requests", state.requests.map(requestRow));
  fill("permissions", state.permissions.map(permissionRow));
  renderEvents(state.events);
  window.OUTGOING = state.outgoing_files;
}

function setStatus(text, cls) {
  const node = $("status");
  node.textContent = text;
  node.className = "status " + (cls || "");
}

async function loop() {
  try {
    await refresh();
    setStatus("en direct", "live");
  } catch (error) {
    if (error.message === "unauthorized") return;
    setStatus("hors ligne", "down");
  }
  timer = setTimeout(loop, 2000);
}

// --- Actions exposées aux boutons

window.decide = (id, approved) =>
  action("POST", `/api/requests/${id}/decision`, { approved });
window.revoke = (id) => action("POST", `/api/permissions/${id}/revoke`);
window.op = (agent, operation, extra = {}) =>
  action("POST", `/api/agents/${agent}/operations`, { op: operation, ...extra });

window.askDiagnostic = (agent) => {
  const line = prompt("Diagnostic (ex. ping 127.0.0.1, port 127.0.0.1 8888, disk) :");
  if (!line) return;
  const [diagnostic, ...rest] = line.trim().split(/\s+/);
  const params = {};
  if (rest[0]) params.destination = rest[0];
  if (rest[1]) params.port = Number(rest[1]);
  window.op(agent, "diagnostic", { diagnostic, parameters: params });
};

window.askSearch = (agent) => {
  const criteria = {};
  const name = prompt("Rechercher un nom contenant (laisser vide pour ignorer) :");
  if (name) criteria.name = name;
  const ext = prompt("Extension (ex. pdf, vide pour ignorer) :");
  if (ext) criteria.extension = ext;
  if (!Object.keys(criteria).length) return alert("Au moins un critère est requis.");
  window.op(agent, "search", { criteria });
};

async function showPanel(title, build) {
  $("detail-title").textContent = title;
  $("detail-body").innerHTML = "Chargement…";
  $("detail").hidden = false;
  $("detail").scrollIntoView({ behavior: "smooth" });
  try {
    await build();
  } catch (error) {
    if (error.message !== "unauthorized") $("detail-body").textContent = "Échec : " + error.message;
  }
}

window.askPush = (agent) => {
  const files = window.OUTGOING || [];
  if (!files.length) return alert("Aucun fichier dans storage/outgoing.");
  const list = files.map((f) => `- ${f.name} (${f.size} o)`).join("\n");
  const filename = prompt("Fichier à envoyer :\n" + list);
  if (filename) window.op(agent, "push", { filename });
};

window.showNetwork = (agent) =>
  showPanel("Réseau — " + agent, async () => {
    const data = await (await api(`/api/agents/${agent}/network`)).json();
    $("detail-body").textContent = data.collected_at
      ? JSON.stringify(data.network_info, null, 2)
      : "Réseau non encore consulté. Utilisez le bouton « Réseau » une fois l'accord donné.";
  });

window.showImages = (agent) =>
  showPanel("Images — " + agent, async () => {
    const { images } = await (await api(`/api/agents/${agent}/images`)).json();
    const body = $("detail-body");
    body.innerHTML = images.length ? "" : "Aucune image enregistrée.";
    for (const name of images) {
      const blob = await (await api(`/api/agents/${agent}/images/${name}`)).blob();
      const figure = document.createElement("figure");
      const image = document.createElement("img");
      image.src = URL.createObjectURL(blob);
      const caption = document.createElement("figcaption");
      caption.textContent = name;
      figure.append(caption, image);
      body.append(figure);
    }
  });

function logout() {
  token = "";
  sessionStorage.removeItem(KEY);
  if (timer) clearTimeout(timer);
  lastEventId = 0;
  $("dashboard").hidden = true;
  $("logout").hidden = true;
  $("login").hidden = false;
  setStatus("—");
}

function start() {
  $("login").hidden = true;
  $("dashboard").hidden = false;
  $("logout").hidden = false;
  loop();
}

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  token = $("token").value;
  $("login-error").hidden = true;
  try {
    await api("/api/state");
    sessionStorage.setItem(KEY, token);
    start();
  } catch (error) {
    token = "";
    $("login-error").hidden = false;
  }
});

$("logout").addEventListener("click", logout);
$("detail-close").addEventListener("click", () => ($("detail").hidden = true));

if (token) start();

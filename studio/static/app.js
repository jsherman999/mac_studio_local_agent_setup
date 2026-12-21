"use strict";
const $ = id => document.getElementById(id);
const paths = {
  branch: "M6 8v8m0 0c0-5 12-1 12-8M9 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0Zm0 14a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM21 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z",
  folder: "M3 5h7l2 3h9v12H3Z",
  file: "M5 3h9l5 5v13H5ZM14 3v6h5",
  plus: "M12 5v14M5 12h14", x: "M6 6l12 12M18 6 6 18",
  up: "M12 20V4m-7 7 7-7 7 7", right: "M4 12h16m-7-7 7 7-7 7",
  left: "M20 12H4m7 7-7-7 7-7", down: "m6 9 6 6 6-6",
  search: "M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0Zm-2 6 5 5",
  sidebar: "M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM9 3v18",
  globe: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM2 12h20M12 2q-9 10 0 20 9-10 0-20",
  code: "m7 7-5 5 5 5m10-10 5 5-5 5M14 4l-4 16",
  terminal: "m4 5 7 7-7 7m9 0h8", stop: "M6 6h12v12H6Z",
  layers: "m12 2 10 5-10 5L2 7ZM2 12l10 5 10-5M2 17l10 5 10-5",
  more: "M5 12h.2M12 12h.2M19 12h.2",
  server: "M4 3h16q1 0 1 2v4q0 1-1 1H4q-1 0-1-1V5q0-2 1-2ZM4 14h16q1 0 1 1v5q0 1-1 1H4q-1 0-1-1v-5q0-1 1-1ZM7 6.5h1M7 17.5h1",
  settings: "m10 2-.8 2.3-2 .9-2.3-.9-2.1 3.6L4.5 10v4l-1.7 2.1 2.1 3.6 2.3-.9 2 .9L10 22h4l.8-2.3 2-.9 2.3.9 2.1-3.6-1.7-2.1v-4l1.7-2.1-2.1-3.6-2.3.9-2-.9L14 2ZM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0",
  tools: "M3 7h4m4 0h10M3 17h10m4 0h4M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0Zm6 10a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z",
  pointer: "m3 3 18 7-8 3-3 8ZM14 14l7 7",
  cpu: "M5 5h14v14H5ZM9 9h6v6H9ZM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  chat: "M21 11a9 9 0 0 1-13 8L3 21l1.6-5A9 9 0 1 1 21 11Z",
  external: "M14 3h7v7M21 3 11 13m9 1v5q0 2-2 2H5q-2 0-2-2V6q0-2 2-2h5",
  reload: "M21 4v6h-6m6 0a9 9 0 1 0-2 8", copy: "M9 9h12v12H9ZM15 5V3H3v12h2",
  trash: "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7",
  edit: "M3 21l1-5L17 3l4 4L8 20Zm11-15 4 4",
};
function node(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", paths[name]);
  path.setAttribute("fill", name === "stop" ? "currentColor" : "none");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", name === "more" ? 3.5 : 1.8);
  path.setAttribute("stroke-linecap", "round");
  path.setAttribute("stroke-linejoin", "round");
  svg.append(path);
  return svg;
}
document.querySelectorAll("[data-icon]").forEach(el => el.append(icon(el.dataset.icon)));
document.querySelectorAll("[title]").forEach(el => el.setAttribute("aria-label", el.title));
function button(text, name, action, compact = false) {
  const el = node("button", compact ? "" : text, compact ? "icon" : "");
  el.type = "button";
  el.title = text;
  el.setAttribute("aria-label", text);
  if (name) el.prepend(icon(name));
  el.onclick = action;
  return el;
}

let config, sessions = [], mode = "chat";
let current = {id: "", turns: []}, controller, pending = false, timer, view;
const mobile = matchMedia("(max-width: 1000px)");
const drafts = new Map();
const setTheme = () => document.documentElement.classList.toggle("dark", localStorage.theme === "dark");
setTheme();
function toast(message) {
  clearTimeout(timer);
  $("toast").textContent = message;
  $("toast").hidden = false;
  timer = setTimeout(() => $("toast").hidden = true, 4200);
}
// Clear credentials saved by older versions of LocalCode.
sessionStorage.removeItem("studio-key");
localStorage.removeItem("studio-key");
async function api(path, method = "GET", data, signal) {
  const res = await fetch("/api/" + path, {
    method, signal, headers: {"Content-Type": "application/json"},
    body: data && JSON.stringify(data)
  });
  if (!res.ok) throw Error((await res.text()).slice(0, 240));
  return path.endsWith("/stream") ? res.body : res.json();
}
async function connect() {
  try {
    config = await api("config");
    $("githubTab").hidden = !config.github;
    $("agent").hidden = !config.repos.length && !config.github;
    $("write").hidden = !$("agent").hidden;
    $("jev").hidden = $("browseJev").hidden = !config.jev;
    for (const repo of config.repos) $("repo").add(new Option(repo));
    await refresh();
    $("startup").hidden = true;
    $("app").hidden = false;
    const id = sessionStorage.session;
    openSession(sessions.some(s => s.id === id) ? id : "");
  } catch (e) {
    $("startup").replaceChildren(node("p", "Could not connect to LocalCode. " + e.message),
      button("Try again", "reload", () => location.reload()));
  }
}

async function refresh() {
  sessions = await api("sessions");
  list();
}
function list() {
  const box = $("sessions");
  box.replaceChildren();
  const today = new Date().setHours(0, 0, 0, 0);
  let last = "";
  for (const s of sessions) {
    if (!s.title.toLowerCase().includes($("query").value.trim().toLowerCase())) continue;
    const age = today - s.updated * 1000;
    const group = age <= 0 ? "Today" : age <= 86400000 ? "Yesterday" : age <= 6*86400000 ? "Previous 7 days" : "Older";
    if (last !== group) box.append(node("div", group, "group"));
    last = group;
    const row = button(s.title, "chat", () => openSession(s.id), true);
    row.className = "session" + (s.id === current.id ? " current" : "");
    row.append(node("span", s.title));
    if (s.running) row.append(node("b", "", "dot"));
    box.append(row);
  }
  if (!last) box.append(node("div", "Sessions", "group"), node("p", sessions.length ? "No matches" : "Your chats will appear here."));
}
$("query").oninput = list;
$("collapse").onclick = () => mobile.matches ? hideMenu() : $("app").classList.add("collapsed");
$("expand").onclick = () => {
  $("app").classList.remove("collapsed");
  if (mobile.matches) $("app").classList.add("menu");
};
function hideMenu() { $("app").classList.remove("menu"); }
$("shade").onclick = hideMenu;
$("new").onclick = () => openSession("");
document.addEventListener("visibilitychange", () => {
  if (document.hidden || $("app").hidden) return;
  refresh().catch(e => toast(e.message));
  if (current.running && !pending) openSession(current.id, true);
});
document.addEventListener("keydown", e => {
  if ($("app").hidden || $("dialog").open) return;
  if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key.toLowerCase() === "o") {
    e.preventDefault();
    openSession("");
  }
  if (e.key === "Escape") { hideMenu(); panel(); }
});
function modal(title, ...items) {
  $("dialogTitle").textContent = title;
  $("options").replaceChildren(...items);
  if (!$("dialog").open) $("dialog").showModal();
}
const dismiss = () => $("dialog").close();
$("dismiss").onclick = dismiss;
$("settings").onclick = () => modal("LocalCode settings",
  node("p", config.models.length + " local models · All connected devices share sessions and enabled tools."),
  ...(config.account ? [node("p", "Every prompt can run commands as " + config.account + " on this Mac, including sudo.")] : []),
  button("Switch to " + (localStorage.theme === "dark" ? "light" : "dark") + " theme", "settings", () => {
    localStorage.theme = localStorage.theme === "dark" ? "light" : "dark"; setTheme(); dismiss();
  }));
$("edit").onclick = () => {
  const title = node("input");
  title.value = current.title;
  title.maxLength = 100;
  title.setAttribute("aria-label", "Session name");
  async function change(remove) {
    try {
      await api("sessions/" + current.id, remove ? "DELETE" : "PATCH", {title:title.value});
      dismiss();
      if (remove) openSession("");
      else $("title").textContent = current.title = title.value.trim();
      await refresh();
    } catch (e) { dismiss(); toast(e.message); }
  }
  const rename = button("Save name", "edit", () => change(false));
  title.onkeydown = e => { if (e.key === "Enter") rename.click(); };
  const del = button("Delete session", "trash", () => modal("Delete session?",
    node("p", "This removes the chat from all connected devices. Worktrees, shell files and Jev jobs are kept."),
    button("Cancel", "x", dismiss), button("Delete permanently", "trash", () => change(true))));
  del.className = "error";
  modal("Session options", title, rename, del);
  title.select();
};

function picker(preferred) {
  const select = $("model");
  const requested = preferred || select.value || localStorage.model;
  select.replaceChildren();
  for (const m of config.models) {
    if (mode !== "agent" || m.worker || config.helper) {
      const helper = !m.worker && config.helper ? " · tools via " + config.helper : "";
      select.add(new Option(m.name + helper, m.id));
    }
  }
  if ([...select.options].some(o => o.value === requested)) select.value = requested;
  $("modelName").textContent = config.models.find(m => m.id === select.value)?.name || "No model";
}
$("model").onchange = () => {
  localStorage.model = $("model").value;
  $("modelName").textContent = config.models.find(m => m.id === $("model").value).name;
};
function setMode(next, focus = true) {
  mode = next;
  picker();
  $("modeBar").hidden = mode === "chat";
  $("modeTitle").textContent = {search:"Web search", jev:"Jev browser task", agent:"Repository agent"}[mode] || "";
  $("hint").textContent = {
    search:"Your prompt goes to SearXNG and its search engines. Only the current prompt is sent.",
    jev:"Jev can interact with sites. Page content and your goal may go to hosted providers and incur charges.",
    agent:$("repo").disabled ? "Continuing in this session’s worktree. Start a new session to switch repos."
                             : "OpenCode edits files and runs tests in a separate worktree from the selected branch."
  }[mode] || "";
  $("jobUrl").hidden = mode !== "jev";
  $("jobUrl").required = mode === "jev";
  $("repoRow").hidden = mode !== "agent";
  $("pickGitHub").hidden = !config.github || $("repo").disabled;
  $("repo").required = mode === "agent";
  $("attach").disabled = mode !== "chat";
  $("web").setAttribute("aria-pressed", mode === "search");
  $("prompt").placeholder = {chat:"Ask anything, or describe a task…", search:"What should I search for?",
    jev:"Describe what Jev should do on the page…", agent:"Describe the change and how to test it…"}[mode];
  $("run").textContent = mode === "jev" ? "Run Jev" : "Run agent";
  busy(!!current.running);
  if (focus) {
    if (mode === "agent" && !$("repo").value) $("repo").focus();
    else (mode === "jev" && !$("jobUrl").value ? $("jobUrl") : $("prompt")).focus();
  }
}
$("reset").onclick = () => setMode("chat");
$("web").onclick = () => setMode(mode === "search" ? "chat" : "search");
$("search").onclick = () => setMode("search");
$("agent").onclick = () => setMode("agent");
$("jev").onclick = () => setMode("jev");
$("write").onclick = () => {
  if (!$("prompt").value) $("prompt").value = "Write a function that ";
  setMode("chat");
};
$("tools").onclick = () => {
  const pick = name => () => { dismiss(); setMode(name); };
  const items = [button("Chat", "chat", pick("chat")), button("Web search", "globe", pick("search"))];
  if (config.jev) items.push(button("Jev browser task", "pointer", pick("jev")));
  if (config.repos.length || config.github) items.push(button("Code in repo", "terminal", pick("agent")));
  modal("Tools", ...items);
};
$("attach").onclick = () => $("file").click();
$("file").onchange = async () => {
  const file = $("file").files[0];
  $("file").value = "";
  if (!file) return;
  if (file.size > 60000) return toast("Choose a text file up to 60 KB.");
  const text = await file.text();
  if (/[\0\ufffd]/.test(text) || text.length + $("prompt").value.length + file.name.length + 8 > 60000)
    return toast("Choose a smaller UTF-8 text file.");
  $("prompt").value += "\n\n" + file.name + "\n" + text + "\n";
  $("prompt").focus();
};

function busy(active) {
  const action = ["jev", "agent"].includes(mode);
  $("send").hidden = active || action;
  $("run").hidden = active || !action;
  $("stop").hidden = !active;
  $("stop").disabled = false;
}
function bottom() {
  $("scroll").scrollTop = $("scroll").scrollHeight;
}
async function openSession(id, reload = false) {
  hideMenu();
  if (pending && !reload) return;
  controller?.abort();
  controller = new AbortController();
  const signal = controller.signal;
  try {
    const next = id ? await api("sessions/" + id, "GET", null, signal) : {id, title:"New session", turns:[]};
    if (signal.aborted) return;
    const workspace = next.turns.find(t => t.workspace);
    const attached = workspace?.repo;
    if (workspace?.ref && config.github) chooseRemote(attached, workspace.ref);
    else if (!reload) $("repo").querySelector("option[data-ref]")?.remove();
    $("repo").disabled = !!attached;
    if (attached || !reload) $("repo").value = attached || "";
    if (!reload) {
      drafts.set(current.id, $("prompt").value);
      $("prompt").value = drafts.get(id) || "";
      $("jobUrl").value = "";
      panel();
      clearBrowser();
      const last = next.turns.at(-1)?.mode;
      const coding = attached && (config.repos.includes(attached) || (config.github && workspace.ref));
      setMode(last === "agent" && coding ? "agent" : "chat", false);
      picker(next.turns.at(-1)?.model || localStorage.model);
    } else if (mode === "agent") {
      setMode(mode, false);
    }
    current = next;
    sessionStorage.session = id;
    $("title").textContent = current.title;
    $("edit").hidden = !id;
    $("chat").classList.toggle("empty", !id);
    busy(!!current.running);
    list();
    $("messages").replaceChildren();
    current.turns.forEach(render);
    if (!current.running && current.background?.length) showBackground(id, current.background, signal);
    if (view === "sources") sources();
    if (view === "code") code();
    bottom();
    if (!mobile.matches && !reload) $("prompt").focus();
    if (current.running) await follow(id, signal);
  } catch (e) {
    if (signal.aborted) return;
    toast(e.message);
    if (current.running) setTimeout(() => { if (!signal.aborted) openSession(current.id, true); }, 2500);
  }
}
function showBackground(id, groups, signal) {
  const box = node("div");
  const path = "sessions/" + id + "/background";
  $("messages").append(box);
  function draw(jobs) {
    groups = jobs;
    box.replaceChildren();
    for (const group of jobs) {
      const row = node("div", undefined, "interrupted");
      const label = group.project ? "Project" : "Home";
      const count = group.count === 1 ? "1 background command" : group.count + " background commands";
      const stop = button("Stop background", "stop", async () => {
        stop.disabled = true;
        try {
          const next = await api(path, "POST", {stop:group.id});
          if (!signal.aborted) draw(next);
        } catch (e) {
          stop.disabled = false;
          if (!signal.aborted) toast(e.message);
        }
      });
      row.append(node("span", label + " · " + count), stop);
      box.append(row);
    }
  }
  draw(groups);
  async function check() {
    if (signal.aborted || !box.childElementCount) return;
    if (!document.hidden) {
      try {
        const next = await api(path, "GET", null, signal);
        if (signal.aborted) return;
        if (JSON.stringify(groups) !== JSON.stringify(next)) draw(next);
      } catch (e) { if (signal.aborted || !box.isConnected) return; }
    }
    setTimeout(check, 5000);
  }
  setTimeout(check, 5000);
}
async function follow(id, signal) {
  const stream = await api("sessions/" + id + "/stream", "GET", null, signal);
  const reader = stream.getReader(), decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const {done, value} = await reader.read();
    if (done || signal.aborted) break;
    buffer += decoder.decode(value, {stream:true});
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) {
      if (!line.trim()) continue; // Blank lines keep quiet task streams alive.
      const update = JSON.parse(line);
      if (update.done) break;
      const box = $("scroll");
      const pinned = box.scrollHeight - box.scrollTop - box.clientHeight < 100;
      $("live").textContent = update.answer;
      if ($("liveLog")) {
        $("liveLog").parentElement.hidden = !update.activity;
        $("liveLog").textContent = update.activity;
        $("liveLog").scrollTop = $("liveLog").scrollHeight;
      }
      $("status").textContent = update.status + "…";
      if (pinned) bottom();
    }
  }
  if (signal.aborted) return;
  openSession(id, true);
  refresh().catch(e => toast(e.message));
}
$("prompt").onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && (!mobile.matches || e.metaKey || e.ctrlKey)) {
    e.preventDefault();
    if (!current.running && !$("send").hidden) $("composer").requestSubmit();
    else if (!current.running && mode === "agent") $("composer").requestSubmit($("run"));
  }
};
$("jobUrl").onkeydown = e => {
  if (e.key === "Enter") { e.preventDefault(); $("prompt").focus(); }
};
$("composer").onsubmit = async e => {
  e.preventDefault();
  if (pending || current.running || !$("prompt").value.trim()) return;
  if (["jev", "agent"].includes(mode) && e.submitter !== $("run")) return;
  const data = {id:current.id, model:$("model").value, prompt:$("prompt").value, mode,
                url:$("jobUrl").value, repo:$("repo").value, ref:$("repo").selectedOptions[0]?.dataset.ref || ""};
  await submitTurn(data);
};
async function submitTurn(data) {
  if (pending || current.running || data.id !== current.id) return;
  pending = true;
  $("send").disabled = true;
  try {
    const {id} = await api("turn", "POST", data);
    if (!data.resume) {
      $("prompt").value = "";
      $("jobUrl").value = "";
      drafts.delete(current.id);
      if (data.mode !== "agent") setMode("chat", false);
    } else {
      $("repo").value = data.repo;
      setMode("agent", false);
    }
    openSession(id, true);
    await refresh();
  } catch (e) { toast(e.message); }
  finally { pending = false; $("send").disabled = false; }
}
$("stop").onclick = async () => {
  $("stop").disabled = true;
  try { await api("sessions/" + current.id + "/stop", "POST"); }
  catch (e) { $("stop").disabled = false; toast(e.message); }
};
async function copy(text) {
  try {
    if (navigator.clipboard) await navigator.clipboard.writeText(text);
    else {
      const input = node("textarea");
      input.value = text;
      document.body.append(input);
      input.select();
      const ok = document.execCommand("copy");
      input.remove();
      if (!ok) throw Error();
    }
    toast("Copied");
  } catch { toast("Clipboard unavailable. Select and copy manually."); }
}
function render(t) {
  const box = $("messages");
  const heading = node("div", undefined, "byline");
  const mark = node("img");
  mark.src = "/mark.svg";
  mark.alt = "";
  heading.append(mark, node("span", t.name));
  const label = {brew:"Mac Studio", search:"SearXNG", jev:"Jev", agent:"OpenCode · " + t.repo}[t.mode];
  if (label) heading.append(node("small", label));
  if (t.helper) heading.append(node("small", "Tools via " + t.helper));
  const answer = node("div", t.answer, "answer");
  box.append(node("div", t.prompt, "user"), heading, answer);
  if (t.activity || (t.status && (t.workspace || t.shell))) {
    const log = node("details", undefined, "activity");
    const output = node("pre", t.activity || "");
    if (t.status) output.id = "liveLog";
    log.hidden = !t.activity;
    log.open = !!t.status || !!t.brew;
    log.append(node("summary", t.brew ? "Homebrew output" : "Commands and tool activity"), output);
    answer.before(log);
  }
  if (t.url) heading.after(node("small", t.url + (t.job ? " · Jev " + t.job : ""), "job"));
  if (t.status) {
    answer.id = "live";
    answer.classList.add("plain");
    const status = node("div", t.status + "…", "status");
    status.id = "status";
    status.setAttribute("role", "status");
    box.append(status);
    return;
  }
  if (t.mode === "agent" && !t.workspace) answer.replaceChildren(node("pre", t.answer));
  // Server-rendered Markdown only. Raw HTML and images are disabled.
  else if (t.html) answer.innerHTML = t.html;
  if (t.resume) {
    const note = node("div", undefined, "interrupted");
    note.append(node("span", "This run reached the old 20-minute limit. The worktree is still here."),
      button("Continue task", "right", () => submitTurn({
        id:t.workspace, mode:"agent", repo:t.repo, ref:t.ref || "", model:$("model").value,
        resume:t.resume, prompt:"Continue the interrupted task in this worktree. Check what already finished, complete the remaining work and verify the result."
      })));
    box.append(note);
  } else if (t.error) box.append(node("div", t.error, "error"));
  const actions = node("div", undefined, "actions");
  if (t.answer) actions.append(button("Copy answer", "copy", () => copy(t.answer), true));
  actions.append(button("Reuse prompt", "edit", () => {
    $("prompt").value = t.brew ? "brew " + t.brew.join(" ") : t.prompt;
    $("jobUrl").value = t.url || "";
    if (t.repo) $("repo").value = t.repo;
    const unavailable = (t.mode === "agent" && !config.repos.includes(t.repo) && !(config.github && t.ref)) ||
      (t.mode === "jev" && !config.jev);
    setMode(unavailable || t.brew || t.mode === "shell" ? "chat" : t.mode);
  }, true));
  if (t.sources) actions.append(button(t.sources.length + (t.sources.length === 1 ? " source" : " sources"),
    "layers", () => { panel("sources"); sources([t]); }));
  if (t.changes) {
    actions.append(button("Changes", "code", () => { panel("code"); code(t); }));
    if (config.github && !current.running && t === [...current.turns].reverse().find(x => x.changes))
      actions.append(button("Commit", "branch", () => { panel("code"); $("code").querySelector(".review")?.click(); }));
  }
  else if (answer.querySelector("pre")) actions.append(button("View code", "code", () => panel("code"), true));
  if (t.seconds != null) actions.append(node("span", t.seconds + "s" + (t.tokens ? " · " + t.tokens + " tokens" : "")));
  box.append(actions);
}
$("messages").onclick = e => {
  const link = e.target.closest("a");
  if (link) { e.preventDefault(); navigate(link.href); }
};

function panel(name) {
  view = name;
  $("panel").hidden = !name;
  for (const tab of document.querySelectorAll("[data-view]")) {
    const selected = name === tab.dataset.view;
    $(tab.dataset.view).hidden = !selected;
    tab.setAttribute("aria-pressed", selected);
    if (selected) $("panelTitle").textContent = tab.title;
  }
  if (name === "github") githubList();
  if (name === "sources") sources();
  if (name === "code") code();
  if (name === "browser" && !$("address").value) $("address").focus();
}
document.querySelectorAll("[data-view]").forEach(el => {
  el.onclick = () => panel(view === el.dataset.view ? null : el.dataset.view);
});
$("close").onclick = () => panel();
function blank(id, name, title, detail) {
  const box = node("div", undefined, "blank");
  box.append(icon(name), node("strong", title), detail);
  $(id).append(box);
}
function sources(turns = [...current.turns].reverse()) {
  const box = $("sources");
  box.replaceChildren();
  for (const turn of turns) {
    if (!turn.sources?.length) continue;
    box.append(node("strong", turn.prompt.slice(0, 90)));
    turn.sources.forEach((s, i) => {
      const item = node("div", undefined, "source");
      const title = button("[" + (i + 1) + "] " + (s.title || s.url), "", () => navigate(s.url));
      const link = node("a", new URL(s.url).host + " ↗");
      link.href = s.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      item.append(title, link, node("p", s.snippet));
      box.append(item);
    });
  }
  if (!box.childElementCount) blank("sources", "layers", "No sources yet", "Search the web or run a Jev task to collect sources here.");
  box.scrollTop = 0;
}
function code(turn = [...current.turns].reverse().find(t => t.changes)) {
  const box = $("code");
  box.replaceChildren();
  if (turn) {
    const item = node("div", undefined, "snippet");
    const row = node("div", undefined, "row");
    row.append(node("strong", turn.repo), button("Copy path", "copy", () => copy(turn.workdir)));
    const patch = renderDiff(turn.changes);
    item.append(row, node("code", turn.branch), node("p", turn.workdir, "muted"));
    if (config.github && !current.running) {
      const review = button("Review & commit", "branch", () => reviewGit(item, current.id));
      review.className = "review";
      item.append(review);
    }
    item.append(node("small", "Changes at the end of this turn"), patch);
    box.append(item);
    box.scrollTop = 0;
  }
  for (const pre of [...$("messages").querySelectorAll(".answer pre")].reverse()) {
    const item = node("div", undefined, "snippet");
    const row = node("div", undefined, "row");
    const name = pre.querySelector("code")?.className.replace(/^language-/, "") || "Plain text";
    row.append(node("strong", name), button("Copy", "copy", () => copy(pre.textContent)));
    item.append(row, node("pre", pre.textContent));
    box.append(item);
  }
  if (!box.childElementCount) blank("code", "code", "No code yet", "Code blocks from this session appear here.");
}
const pages = [];
function clearBrowser() {
  pages.length = 0;
  $("frame").removeAttribute("src");
  $("frame").hidden = $("external").hidden = $("frameHelp").hidden = true;
  $("address").value = "";
  $("browserBlank").hidden = false;
  $("back").disabled = $("reload").disabled = true;
}
function navigate(input) {
  let url;
  try {
    url = new URL(/^[a-z]+:/i.test(input) ? input : "https://" + input);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) throw Error();
  } catch { return toast("Enter an HTTP or HTTPS address without credentials."); }
  if (pages.at(-1) !== url.href) pages.push(url.href);
  $("back").disabled = pages.length < 2;
  $("reload").disabled = false;
  $("address").value = $("external").href = $("frame").src = url.href;
  $("frame").hidden = $("external").hidden = $("frameHelp").hidden = false;
  $("browserBlank").hidden = true;
  panel("browser");
}
$("navigate").onsubmit = e => { e.preventDefault(); navigate($("address").value.trim()); };
$("back").onclick = () => { pages.pop(); navigate(pages.at(-1)); };
$("reload").onclick = () => navigate(pages.at(-1));
$("browseJev").onclick = () => {
  $("jobUrl").value = pages.at(-1);
  panel();
  setMode("jev");
};
function renderDiff(text) {
  const patch = node("pre", undefined, "diff");
  for (const line of text.split("\n")) {
    const kind = line.startsWith("+") ? "addition" : line.startsWith("-") ? "deletion" : "";
    patch.append(node("span", line + "\n", kind));
  }
  return patch;
}
function chooseRemote(name, ref) {
  $("repo").querySelector("option[data-ref]")?.remove();
  const option = new Option(name + " · " + ref, name);
  option.dataset.ref = ref;
  $("repo").add(option);
  $("repo").value = name;
}
$("pickGitHub").onclick = () => panel("github");
let githubFilter = "";
async function githubList(refresh = false) {
  const box = $("github"), list = node("div", "Loading repositories…", "repoList");
  const row = node("div", undefined, "row");
  const subtitle = node("small", "@" + config.github);
  row.append(subtitle, button("Refresh repositories", "reload", () => githubList(true), true));
  const input = node("input");
  input.type = "search";
  input.placeholder = "Find a GitHub repository";
  input.setAttribute("aria-label", input.placeholder);
  input.value = githubFilter;
  box.replaceChildren(row, input, list);
  box.scrollTop = 0;
  try {
    const {repos, user} = await api("github" + (refresh ? "?refresh=1" : ""));
    subtitle.textContent = "@" + user + " · " + repos.length + " repositories";
    function filter() {
      githubFilter = input.value;
      list.replaceChildren();
      for (const repo of repos) {
        if (!repo.full_name.toLowerCase().includes(githubFilter.trim().toLowerCase())) continue;
        const open = button(repo.full_name.split("/")[1], "folder", () => githubFiles(repo));
        open.append(node("small", repo.private ? "Private" : "Public"));
        list.append(open);
      }
      if (!list.childElementCount) list.textContent = "No matching repositories.";
    }
    input.oninput = filter;
    filter();
  } catch (e) { list.textContent = e.message; }
}
async function githubFiles(repo, branch = "", path = "", refresh = false) {
  const box = $("github"), body = node("div", "Reading GitHub files…", "repoList");
  const row = node("div", undefined, "row"), name = repo.full_name;
  row.append(button("All repositories", "left", () => githubList()),
    button("Refresh files", "reload", () => githubFiles(repo, branch, path, true), true));
  box.replaceChildren(row, node("strong", name), body);
  box.scrollTop = 0;
  const params = new URLSearchParams({repo:name, branch, path, refresh:refresh ? "1" : "0"});
  try {
    const tree = await api("github/tree?" + params);
    if (!body.isConnected) return;
    if (!tree.branches.length) { body.textContent = "This repository has no branches yet."; return; }
    branch = tree.branch;
    const picker = node("select");
    picker.setAttribute("aria-label", "GitHub branch");
    for (const ref of tree.branches) picker.add(new Option(ref));
    picker.value = branch;
    picker.onchange = () => githubFiles(repo, picker.value);
    const controls = node("div", undefined, "row");
    const start = button($("repo").disabled ? "New session" : "Code in repo", "terminal", async () => {
      if (pending) return;
      if ($("repo").disabled || current.running) await openSession("");
      chooseRemote(name, branch);
      panel();
      setMode("agent");
    });
    start.className = "primary";
    controls.append(picker, start);
    body.replaceChildren(controls);
    if (path) {
      const parent = path.split("/").slice(0, -1).join("/");
      body.append(button(path, "left", () => githubFiles(repo, branch, parent)));
    }
    if (tree.entries) {
      for (const entry of tree.entries) {
        const child = path ? path + "/" + entry.name : entry.name;
        const open = button(entry.name, entry.kind === "tree" ? "folder" : "file",
          () => githubFiles(repo, branch, child));
        if (entry.kind === "commit") { open.disabled = true; open.append(node("small", "Submodule")); }
        body.append(open);
      }
    } else {
      const link = node("a", "Download file");
      params.set("download", "1");
      params.set("refresh", "0");
      params.set("branch", branch);
      link.download = path.split("/").at(-1);
      link.href = "/api/github/tree?" + params;
      const actions = node("div", undefined, "row");
      actions.append(link);
      if (tree.text !== undefined) actions.append(button("Copy", "copy", () => copy(tree.text)));
      body.append(actions, tree.text !== undefined ? node("pre", tree.text) :
        node("p", "Download this binary or large file to view it."));
    }
  } catch (e) { body.textContent = e.message; }
}
async function reviewGit(item, sid, notice = "") {
  const post = data => api("sessions/" + sid + "/git", "POST", data);
  const pane = node("div", undefined, "publish");
  const refresh = button("Reload changes", "reload", () => reviewGit(item, sid), true);
  const row = node("div", undefined, "row");
  row.append(node("strong", "Review changes"), refresh);
  const status = node("p", notice || "Reading worktree…");
  status.setAttribute("role", "status");
  item.replaceChildren(row, status, pane);
  try {
    const state = await post({action:"review"});
    if (!pane.isConnected) return;
    const {last, target, version, head, branch} = state;
    const saved = last?.head === head && last.target === target;
    const published = saved && last.pushed ? last.push_branch || last.branch : "";
    status.textContent = notice || (saved ? last.error || (published ?
      "Pushed " + head.slice(0, 8) + " to " + published : "Committed " + head.slice(0, 8)) : "");
    pane.append(node("strong", target || "Local commit only"), node("small", "Local branch · " + branch));
    const picker = node("select"), custom = node("input");
    picker.setAttribute("aria-label", "Push to branch");
    const preferred = (saved && !state.changed && !last.pushed && last.push_branch) || state.push_branch;
    const refs = new Set([state.push_branch, ...state.branches, branch, preferred]);
    for (const ref of refs) picker.add(new Option(ref, ref));
    picker.add(new Option("New branch…", ""));
    picker.value = preferred;
    custom.hidden = true;
    custom.placeholder = "New branch name";
    custom.setAttribute("aria-label", custom.placeholder);
    const selected = () => picker.value || custom.value.trim();
    const note = node("small");
    if (target && (state.changed || saved)) {
      const label = node("label", "Push to");
      label.append(picker);
      pane.append(label, custom, note);
      if (state.warning) pane.append(node("small", state.warning, "error"));
    }
    if (last?.pushed && last.head === head && last.target === target) {
      const link = node("a", "Open commit on GitHub ↗");
      link.href = "https://github.com/" + target + "/commit/" + head;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      pane.append(link);
    }
    const message = node("textarea");
    message.placeholder = "Commit message";
    message.setAttribute("aria-label", "Commit message");
    message.maxLength = 4096;
    const actions = node("div", undefined, "row");
    let pushButton;
    function showDestination() {
      custom.hidden = !!picker.value;
      const ref = selected();
      if (!pushButton) return;
      pushButton.disabled = !ref || (!state.changed && ref === published);
      note.textContent = !ref ? "Enter a branch name." :
        !state.changed && ref === published ? "Already pushed to " + ref + "." :
        !state.warning && !state.branches.includes(ref) ? "Creates " + ref + " on GitHub." :
        "Push directly to " + ref + " on GitHub.";
    }
    picker.onchange = () => { showDestination(); if (!picker.value) custom.focus(); };
    custom.oninput = showDestination;
    function action(label, type, primary) {
      const el = button(label, "branch", async () => {
        if (type !== "push" && !message.value.trim()) return message.focus();
        if (type !== "commit" && !selected()) return custom.focus();
        refresh.disabled = message.disabled = picker.disabled = custom.disabled = true;
        for (const b of actions.children) b.disabled = true;
        status.textContent = type === "commit" ? "Committing…" : "Publishing to GitHub…";
        try {
          const result = await post({action:type, version, target, message:message.value,
                                     push_branch:selected() || state.push_branch});
          if (item.isConnected) reviewGit(item, sid, result.error || (result.pushed ?
            "Pushed " + result.head.slice(0, 8) + " to " + result.push_branch :
            "Committed " + result.head.slice(0, 8)));
        } catch (e) {
          status.textContent = e.message;
          refresh.disabled = message.disabled = picker.disabled = custom.disabled = false;
          for (const b of actions.children) b.disabled = false;
          showDestination();
        }
      });
      if (primary) el.className = "primary";
      if (type !== "commit") pushButton = el;
      actions.append(el);
    }
    if (state.changed) {
      pane.append(node("small", "Includes all tracked changes and new files that Git does not ignore."));
      if (state.truncated) pane.append(node("p", "Preview truncated. Check the full worktree on the Mac.", "error"));
      pane.append(node("pre", state.stat), message);
      action("Commit", "commit", !target);
      if (target) action("Commit & push", "publish", true);
      pane.append(actions, renderDiff(state.diff));
    } else {
      pane.append(node("small", "Working tree clean · " + head.slice(0, 8)));
      if (target && saved) {
        action("Push to GitHub", "push", true);
        pane.append(actions);
      }
    }
    showDestination();
  } catch (e) { status.textContent = e.message; }
}
connect();

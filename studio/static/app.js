"use strict";
const $ = id => document.getElementById(id);
const paths = {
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
// Clear credentials saved by older versions of Studio.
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
    $("agent").hidden = !config.repos.length;
    $("write").hidden = !!config.repos.length;
    $("jev").hidden = $("browseJev").hidden = !config.jev;
    for (const repo of config.repos) $("repo").add(new Option(repo));
    await refresh();
    $("startup").hidden = true;
    $("app").hidden = false;
    const id = sessionStorage.session;
    openSession(sessions.some(s => s.id === id) ? id : "");
  } catch (e) {
    $("startup").replaceChildren(node("p", "Could not connect to Studio. " + e.message),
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
  if (!document.hidden && !$("app").hidden) refresh().catch(e => toast(e.message));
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
$("settings").onclick = () => modal("Studio settings",
  node("p", config.models.length + " local models · All connected devices share sessions and enabled tools."),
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
    node("p", "This removes the chat from all connected devices. Worktrees and Jev jobs are kept."),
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
    if (mode !== "agent" || m.worker) select.add(new Option(m.name, m.id));
  }
  if ([...select.options].some(o => o.value === requested)) select.value = requested;
  $("modelName").textContent = select.selectedOptions[0]?.text || "No model";
}
$("model").onchange = () => {
  localStorage.model = $("model").value;
  $("modelName").textContent = $("model").selectedOptions[0].text;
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
                             : "OpenCode edits files and runs tests in a separate worktree from the latest commit."
  }[mode] || "";
  $("jobUrl").hidden = mode !== "jev";
  $("jobUrl").required = mode === "jev";
  $("repo").hidden = mode !== "agent";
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
  if (config.repos.length) items.push(button("Code in repo", "terminal", pick("agent")));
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
  const action = mode === "jev" || mode === "agent";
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
    const attached = next.turns.find(t => t.workspace)?.repo;
    $("repo").disabled = !!attached;
    if (attached || !reload) $("repo").value = attached || "";
    if (!reload) {
      drafts.set(current.id, $("prompt").value);
      $("prompt").value = drafts.get(id) || "";
      $("jobUrl").value = "";
      panel();
      clearBrowser();
      setMode(attached && config.repos.includes(attached) && next.turns.at(-1).mode === "agent" ? "agent" : "chat", false);
      picker(next.turns.at(-1)?.model || localStorage.model);
    } else if (mode === "agent") {
      setMode("agent", false);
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
      const update = JSON.parse(line);
      if (update.done) break;
      const box = $("scroll");
      const pinned = box.scrollHeight - box.scrollTop - box.clientHeight < 100;
      $("live").textContent = update.answer;
      if ($("liveLog")) {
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
  if ((mode === "jev" || mode === "agent") && e.submitter !== $("run")) return;
  const data = {id:current.id, model:$("model").value, prompt:$("prompt").value, mode,
                url:$("jobUrl").value, repo:$("repo").value};
  pending = true;
  $("send").disabled = true;
  try {
    const {id} = await api("turn", "POST", data);
    $("prompt").value = "";
    $("jobUrl").value = "";
    drafts.delete(current.id);
    if (data.mode !== "agent") setMode("chat", false);
    openSession(id, true);
    await refresh();
  } catch (e) { toast(e.message); }
  finally { pending = false; $("send").disabled = false; }
};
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
  const label = {search:"SearXNG", jev:"Jev", agent:"OpenCode · " + t.repo}[t.mode];
  if (label) heading.append(node("small", label));
  const answer = node("div", t.answer, "answer");
  box.append(node("div", t.prompt, "user"), heading, answer);
  if (t.workspace) {
    const log = node("details", undefined, "activity");
    const output = node("pre", t.activity || "");
    if (t.status) output.id = "liveLog";
    log.open = !!t.status;
    log.append(node("summary", "Commands and tool activity"), output);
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
  if (t.error) box.append(node("div", t.error, "error"));
  const actions = node("div", undefined, "actions");
  if (t.answer) actions.append(button("Copy answer", "copy", () => copy(t.answer), true));
  actions.append(button("Reuse prompt", "edit", () => {
    $("prompt").value = t.prompt;
    $("jobUrl").value = t.url || "";
    if (t.repo) $("repo").value = t.repo;
    setMode(t.mode === "agent" && !config.repos.includes(t.repo) || t.mode === "jev" && !config.jev ? "chat" : t.mode);
  }, true));
  if (t.sources) actions.append(button(t.sources.length + (t.sources.length === 1 ? " source" : " sources"),
    "layers", () => { panel("sources"); sources([t]); }));
  if (t.changes) actions.append(button("Changes", "code", () => { panel("code"); code(t); }));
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
    const patch = node("pre", undefined, "diff");
    for (const line of turn.changes.split("\n")) {
      const kind = line.startsWith("+") ? "addition" : line.startsWith("-") ? "deletion" : "";
      patch.append(node("span", line + "\n", kind));
    }
    item.append(row, node("code", turn.branch), node("p", turn.workdir, "muted"), patch);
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
connect();

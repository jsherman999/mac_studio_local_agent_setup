#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp>=3.11,<4", "httpx>=0.27", "mcp>=2.3,<3", "markdown-it-py>=3,<5"]
# ///
"""Shared LAN chat server. Sessions outlive browser tabs."""
import argparse
import asyncio
import ipaddress
import json
import os
import pwd
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx
from aiohttp import web
from markdown_it import MarkdownIt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import agents
from studio.github import GitHub, GitError, Publication
from studio.workspace import Workspace, WorkerError

STREAM_KEEPALIVE = 15
OLD_RUN_TIMEOUT = "OpenCode timed out. Review the command log before continuing."
STATIC = Path(__file__).parent / "static"
STATE = Path.home() / ".local/share/local-agent/studio"
MD = MarkdownIt("commonmark", {"html": False}).enable("table").disable("image")
MD.validateLink = agents.web_url
TAILNET = ipaddress.ip_network("100.64.0.0/10")
TAILNET_POLL = 15
TAILNET_NAMES = web.AppKey("tailnet_names", set)


def network():
    """Bind to one private Ethernet/Wi-Fi address, never a wildcard."""
    output = subprocess.check_output(["/sbin/ifconfig", "-a"], text=True)
    private = [ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
    for block in re.split(r"(?m)^(?=\w+: flags=)", output):
        if re.match(r"en\d+: flags=", block):
            for addr, mask in re.findall(r"inet ([0-9.]+) netmask (0x[0-9a-f]+)", block):
                subnet = ipaddress.ip_interface(f"{addr}/{ipaddress.ip_address(int(mask, 16))}").network
                if any(subnet.subnet_of(n) for n in private):
                    return addr, subnet
    raise SystemExit("No private LAN address on an en interface. Try make web.")


def tailscale(output=None):
    """This Mac's Tailscale IPv4 address, or None while Tailscale is down."""
    if output is None:
        output = subprocess.check_output(["/sbin/ifconfig", "-a"], text=True)
    for block in re.split(r"(?m)^(?=\w+: flags=)", output):
        if re.match(r"utun\d+: flags=", block):
            for addr in re.findall(r"inet ([0-9.]+) ", block):
                if ipaddress.ip_address(addr) in TAILNET:
                    return addr
    return None


def tailscale_status(*, peers=False):
    cli = (shutil.which("tailscale") or next((p for p in (
        "/usr/local/bin/tailscale", "/opt/homebrew/bin/tailscale",
        "/Applications/Tailscale.app/Contents/MacOS/Tailscale") if os.access(p, os.X_OK)), None))
    if not cli:
        return {}
    command = [cli, "status", "--json"]
    if not peers:
        command.append("--peers=false")
    try:
        return json.loads(subprocess.check_output(command, text=True, timeout=5, stderr=subprocess.DEVNULL))
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def tailscale_names(output=None):
    """This Mac's MagicDNS names, full and short. Empty when MagicDNS is off or the CLI is missing."""
    try:
        status = tailscale_status() if output is None else json.loads(output)
        name = status["Self"]["DNSName"].rstrip(".").lower()
    except (ValueError, KeyError, TypeError, AttributeError):
        return set()
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", name):
        return set()
    return {name, name.split(".")[0]}


def tailscale_connection(local, remote):
    """Check both socket addresses against the Mac's current Tailscale network map."""
    status = tailscale_status(peers=True)

    def assigned(node, address):
        ips = node.get("TailscaleIPs") if isinstance(node, dict) else None
        return isinstance(ips, list) and address in ips

    try:
        if status["BackendState"] != "Running" or not assigned(status["Self"], local):
            return False
        # Also support the Mac connecting to its own Tailscale address.
        return local == remote or any(assigned(node, remote) for node in status["Peer"].values())
    except (KeyError, TypeError, AttributeError):
        return False


def allowed_peer(addr, remote, subnet):
    """Loopback serves loopback, the Tailscale address serves the tailnet, the LAN address its subnet."""
    local, peer = ipaddress.ip_address(addr), ipaddress.ip_address(remote)
    if local.is_loopback:
        return peer.is_loopback
    if local in TAILNET:
        return peer in TAILNET
    return subnet is not None and peer in subnet


def allowed_hosts(addr, port, names=()):
    """Host headers a listener answers to. Only the Tailscale listener answers to MagicDNS names."""
    hosts = {f"{addr}:{port}"}
    if addr == "127.0.0.1":
        hosts.add(f"localhost:{port}")
    elif ipaddress.ip_address(addr) in TAILNET:
        hosts.update(f"{name}:{port}" for name in names)
    return hosts


def guard(subnet):
    @web.middleware
    async def check(request, handler):
        addr, port = request.transport.get_extra_info("sockname")[:2]
        valid_peer = allowed_peer(addr, request.remote, subnet)
        host = request.headers.get("Host", "").lower()
        hosts = allowed_hosts(addr, port, request.app[TAILNET_NAMES])
        if not valid_peer or host not in hosts or request.headers.get("Origin", "http://" + host) != "http://" + host:
            raise web.HTTPForbidden()
        try:
            return await handler(request)
        except WorkerError as exc:
            raise web.HTTPConflict(text=str(exc)) from exc
    return check


async def headers(request, response):
    response.headers.update({
        "Content-Security-Policy": "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
                                   "object-src 'none'; form-action 'self'; frame-src https: http:",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Resource-Policy": "same-origin",
    })


async def body(request):
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    try:
        data = await request.json()
        if isinstance(data, dict) and all(isinstance(v, str) for v in data.values()):
            for value in data.values():
                value.encode("utf-8")  # Reject unpaired JSON surrogates before SQLite or HTTP.
            return data
    except (ValueError, RecursionError):
        pass
    raise web.HTTPBadRequest(text="Expected JSON with text fields.")


class LocalCode:
    def __init__(self, directory, subnet=None):
        self.directory = directory.resolve()
        self.db = sqlite3.connect(directory / "sessions.sqlite3")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, title TEXT, updated REAL);
            CREATE TABLE IF NOT EXISTS turns(
                id INTEGER PRIMARY KEY, session TEXT REFERENCES sessions(id) ON DELETE CASCADE, data TEXT);
            CREATE TABLE IF NOT EXISTS publications(
                session TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE, data TEXT);
            CREATE INDEX IF NOT EXISTS by_session ON turns(session);
        """)
        self.active = {}
        self.workers = {}
        self.publishing = {}
        self.github = GitHub(self.directory)
        # Existing STUDIO_SHELL=1 installations stay sandboxed on upgrade.
        self.shell = os.getenv("STUDIO_SHELL", "0")
        self.shell_user = pwd.getpwuid(os.geteuid()).pw_name if self.shell == "full" else ""
        self.shell_lan = subnet if subnet is not None and str(subnet) == os.getenv("STUDIO_SHELL_LAN") else None
        self.shell_tailscale = os.getenv("STUDIO_SHELL_TAILSCALE") == "1"
        self.queue = asyncio.Lock()
        self.repos = agents.repositories()
        agents.local(agents.CFG.searxng_url)
        if agents.JEV:
            agents.local(agents.JEV)

    async def start(self, app):
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(agents.CFG.request_timeout, connect=5),
                                        trust_env=False)
        self.models = agents.configured_models()

    async def close(self, app):
        tasks = [task for task, _ in self.active.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(*(worker.close() for worker in self.workers.values()))
        await asyncio.gather(*self.publishing.values(), return_exceptions=True)
        await self.client.aclose()
        self.db.close()

    async def shell_enabled(self, request):
        if self.shell == "1":
            return True
        if self.shell != "full" or os.geteuid() == 0:
            return False
        peer = ipaddress.ip_address(request.remote)
        if peer in TAILNET and self.shell_tailscale:
            local = request.transport.get_extra_info("sockname")[0]
            if not await asyncio.to_thread(tailscale_connection, local, request.remote):
                raise web.HTTPServiceUnavailable(text="LocalCode could not verify this Tailscale connection on the Mac.")
            return True
        return peer.is_loopback or (self.shell_lan is not None and peer in self.shell_lan)

    def helper(self):
        # Some locally discovered chat models do not implement OpenCode tools.
        return next((m for m in self.models.values() if m.get("worker")), None)

    async def config(self, request):
        account = self.shell_user if await self.shell_enabled(request) else ""
        # At boot the web daemon can start before the user's local model servers.
        self.models = await agents.discover(self.client)
        helper = self.helper() if account else None
        return web.json_response({
            "models": [{"id": key, "name": m["name"], "worker": bool(m.get("worker"))}
                       for key, m in self.models.items()],
            "account": account, "helper": helper["name"] if helper else "",
            "repos": list(self.repos), "jev": bool(agents.JEV), "github": self.github.user,
        })

    async def github_list(self, request):
        items = await self.github.catalog(request.query.get("refresh") == "1")
        return web.json_response({"user": self.github.user, "repos": list(items.values())})

    async def github_tree(self, request):
        query = request.query
        name, branch, path = (query.get(k, "") for k in ("repo", "branch", "path"))
        if query.get("download") == "1":
            response = web.StreamResponse(headers={"Content-Type": "application/octet-stream",
                                                   "Content-Disposition": "attachment"})
            return await self.github.download(name, branch, path, response, request)
        return web.json_response(await self.github.browse(name, branch, path, query.get("refresh") == "1"))

    async def publish(self, sid, name, data):
        try:
            repo = await self.github.checkout(name) if "/" in name else self.repos.get(name)
            if not repo:
                raise GitError("This repository is no longer enabled.")
            job = Workspace(self.directory, repo, sid)
            previous = self.db.execute("SELECT data FROM publications WHERE session=?", (sid,)).fetchone()
            last = json.loads(previous[0]) if previous else None
            action = data.get("action", "review")
            if action == "push" and (not last or data.get("version", "").split(".")[0] != last["head"]
                                     or data.get("target") != last["target"]):
                raise GitError("Only a commit made in this LocalCode session can be pushed.")
            result = await Publication(self.github, job, name).run(data)
            if action == "review":
                result["last"] = last
            else:
                with self.db:
                    self.db.execute("INSERT OR REPLACE INTO publications VALUES(?,?)", (sid, json.dumps(result)))
            return result
        finally:
            self.publishing.pop(sid, None)

    async def git_action(self, request):
        sid = request.match_info["sid"]
        data = await body(request)
        self.session(sid)
        if sid in self.active or sid in self.publishing:
            raise web.HTTPConflict(text="Wait for the session to finish.")
        name = next((t["repo"] for t in self.history(sid) if t.get("workspace") == sid), None)
        if not name or not self.github.user:
            raise web.HTTPForbidden(text="Select a coding session with GitHub enabled.")
        # A phone disconnect must not interrupt a local commit halfway through.
        task = asyncio.create_task(self.publish(sid, name, data))
        self.publishing[sid] = task
        return web.json_response(await asyncio.shield(task))

    async def sessions(self, request):
        rows = self.db.execute("SELECT * FROM sessions ORDER BY updated DESC")
        return web.json_response([dict(row, running=row["id"] in self.active,
                                       background=bool(self.background(row["id"]))) for row in rows])

    def background(self, sid):
        return [dict(id=worker.id, project=project, count=len(worker.jobs))
                for (session, project), worker in self.workers.items() if session == sid]

    async def background_jobs(self, request):
        sid = request.match_info["sid"]
        self.session(sid)
        if request.method == "POST":
            data = await body(request)
            if not await self.shell_enabled(request) or (not ipaddress.ip_address(request.remote).is_loopback
                                                         and "Origin" not in request.headers):
                raise web.HTTPForbidden()
            if sid in self.active:
                raise web.HTTPConflict(text="Wait for this reply to finish.")
            for (session, _), worker in list(self.workers.items()):
                if session == sid and worker.id == data.get("stop"):
                    await asyncio.shield(worker.close())
                    break
        return web.json_response(self.background(sid))

    def session(self, sid):
        row = self.db.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            raise web.HTTPNotFound(text="Session no longer exists.")
        return dict(row)

    def history(self, sid):
        return [json.loads(row[0]) for row in self.db.execute(
            "SELECT data FROM turns WHERE session=? ORDER BY id", (sid,))]

    def resumable(self, sid, turns):
        # Only offer a follow-up on the last interrupted project turn. Never
        # silently recreate a missing checkout or resubmit a web action.
        last = turns[-1] if turns else {}
        return (last.get("mode") == "agent" and last.get("workspace") == sid
                and last.get("error") == OLD_RUN_TIMEOUT
                and (self.directory / "worktrees" / sid / "checkout" / ".git").is_file())

    async def detail(self, request):
        sid = request.match_info["sid"]
        info = self.session(sid)
        turns = self.history(sid)
        for turn in turns:
            if turn["mode"] != "agent" or turn.get("workspace"):
                turn["html"] = MD.render(turn["answer"])
        if sid in self.active:
            active = self.active[sid][1]
            turns[-1] = dict(active, answer=self.live_answer(active))
        elif self.resumable(sid, turns):
            turns[-1]["resume"] = str(len(turns))
        return web.json_response(dict(info, turns=turns, running=sid in self.active, background=self.background(sid)))

    async def change(self, request):
        sid = request.match_info["sid"]
        if request.method == "DELETE":
            self.session(sid)
            if sid in self.active or sid in self.publishing:
                raise web.HTTPConflict(text="Wait for the running task to finish.")
            if self.background(sid):
                raise web.HTTPConflict(text="Stop background commands in this session before deleting it.")
            self.db.execute("DELETE FROM sessions WHERE id=?", (sid,))
        else:
            title = (await body(request)).get("title", "").strip()
            if not title:
                raise web.HTTPBadRequest(text="Enter a session name.")
            self.session(sid)
            self.db.execute("UPDATE sessions SET title=? WHERE id=?", (title[:100], sid))
        self.db.commit()
        return web.json_response({})

    async def submit(self, request):
        data = await body(request)
        prompt = data.get("prompt", "").strip()
        sid = data.get("id", "")
        model = self.models.get(data.get("model"))
        mode = data.get("mode", "chat")
        if "resume" in data and (not sid or mode != "agent"):
            raise web.HTTPBadRequest(text="Open the interrupted repository session to continue.")
        # Permissions are a property of the service, never a browser option.
        enabled = await self.shell_enabled(request)
        if mode == "shell":  # Older tabs can still submit a prompt during an upgrade.
            if not enabled:
                raise web.HTTPForbidden(text="Commands are disabled on this connection.")
            mode = "chat"
        if (not prompt or len(prompt) > 60000 or not model
                or mode not in ("chat", "search", "jev", "agent")):
            raise web.HTTPBadRequest(text="Check the model, tool and prompt (up to 60,000 characters).")
        turn = dict(prompt=prompt, mode=mode, model=data["model"], name=model["name"],
                    started=time.time(), answer="", status="Queued")
        full = enabled and self.shell == "full"
        if full:
            if not ipaddress.ip_address(request.remote).is_loopback and "Origin" not in request.headers:
                raise web.HTTPForbidden(text="Use the LocalCode page on this Mac.")
            turn["shellUser"] = self.shell_user
            if not model.get("worker"):
                helper = self.helper()
                if not helper:
                    raise web.HTTPServiceUnavailable(text="No local OpenCode model is configured.")
                turn["helper"] = helper["name"]
                model = dict(model, worker=helper["worker"])
        if mode == "search" and len(prompt) > 1000:
            raise web.HTTPBadRequest(text="Keep the search query under 1,000 characters.")
        if mode == "jev":
            url = data.get("url", "").strip()
            if not agents.JEV or not agents.jev_url(url) or len(prompt) > 8000:
                raise web.HTTPBadRequest(text="Jev needs a public web URL and a goal up to 8,000 characters.")
            turn["url"] = url
        if mode == "agent":
            name = data.get("repo", "")
            remote = None
            if self.github.user and name.lower().startswith(self.github.user.lower() + "/"):
                remote = (await self.github.catalog()).get(name)
            if not model.get("worker") or (name not in self.repos and not remote):
                raise web.HTTPForbidden(text="Choose a configured repository and OpenCode model.")
            turn["repo"] = name
            if remote:
                turn["ref"] = data.get("ref") or remote["default_branch"]
        if sid in self.active or sid in self.publishing or len(self.active) >= 6:
            raise web.HTTPConflict(text="Session or LocalCode busy. Please wait for a turn to finish.")
        if sid:
            self.session(sid)
        else:
            sid = secrets.token_hex(16)
            self.db.execute("INSERT INTO sessions VALUES(?,?,?)", (sid, " ".join(prompt.split())[:64], time.time()))
        history = self.history(sid)
        if "resume" in data:
            if data["resume"] != str(len(history)) or not self.resumable(sid, history):
                raise web.HTTPConflict(text="This task has changed. Reload the session before continuing.")
            turn["resuming"] = True
        if mode != "agent" and (full or (self.shell == "1" and model.get("worker") and mode == "chat")):
            turn["shell"] = sid
        if mode == "agent":
            attached = next((t["repo"] for t in history if t.get("workspace")), None)
            if attached and attached != turn["repo"]:
                raise web.HTTPConflict(text="Start a new session to work in another repository.")
            if attached and "/" in attached:
                turn["ref"] = next(t["ref"] for t in history if t.get("workspace"))
            turn["workspace"] = sid
        # Persist the prompt before starting work. Never replay a tool on restart.
        saved = dict(turn, error="Interrupted by a server restart. Check any tool job before retrying.")
        saved.pop("status")
        row = self.db.execute("INSERT INTO turns(session,data) VALUES(?,?)", (sid, json.dumps(saved))).lastrowid
        self.db.execute("UPDATE sessions SET updated=? WHERE id=?", (time.time(), sid))
        self.db.commit()
        task = asyncio.create_task(self.execute(model, history, turn))
        self.active[sid] = (task, turn)
        task.add_done_callback(lambda done: self.finish(sid, row, turn, done))
        return web.json_response({"id": sid}, status=202)

    async def execute(self, model, history, turn):
        async with self.queue:
            await agents.run(self.client, model, history, turn, self.repos, self.directory, self.github, self.workers)

    def finish(self, sid, row, turn, task):
        if task.cancelled():
            turn["error"] = "Stopped"
        elif error := task.exception():
            if isinstance(error, (agents.Failure, WorkerError)):
                turn["error"] = str(error)
            else:
                code = f"HTTP {error.response.status_code}" if isinstance(error, httpx.HTTPStatusError) else type(error).__name__
                turn["error"] = f"{turn['status']} failed ({code}). Check the service on the Mac Studio."
                if turn["mode"] == "jev":
                    turn["error"] += " Check Jev before resubmitting."
        turn["seconds"] = round(time.time() - turn["started"], 1)
        turn.pop("status", None)
        del self.active[sid]
        with self.db:
            self.db.execute("UPDATE turns SET data=? WHERE id=?", (json.dumps(turn), row))
            self.db.execute("UPDATE sessions SET updated=? WHERE id=?", (time.time(), sid))

    @staticmethod
    def live_answer(turn):
        # A helper report is internal until the selected model writes its reply.
        if (turn.get("helper") or turn.get("sources")) and turn.get("shellUser") and "localResult" not in turn:
            return ""
        return turn["answer"]

    async def stream(self, request):
        sid = request.match_info["sid"]
        self.session(sid)
        response = web.StreamResponse(headers={"Content-Type": "application/x-ndjson"})
        await response.prepare(request)
        last = ""
        last_write = time.monotonic()
        while sid in self.active:
            turn = self.active[sid][1]
            line = json.dumps({"answer": self.live_answer(turn), "status": turn["status"],
                               "activity": turn.get("activity", "")})
            if line != last:
                await response.write((line + "\n").encode())
                last = line
                last_write = time.monotonic()
            elif time.monotonic() - last_write >= STREAM_KEEPALIVE:
                # Blank NDJSON line keeps idle connections alive without
                # retransmitting the entire tool log or signaling progress.
                await response.write(b"\n")
                last_write = time.monotonic()
            await asyncio.sleep(0.12)
        await response.write(b'{"done":true}\n')
        return response

    async def stop(self, request):
        sid = request.match_info["sid"]
        if sid in self.active:
            self.active[sid][0].cancel()
        return web.json_response({})


def application(directory, subnet=None):
    studio = LocalCode(directory, subnet)
    app = web.Application(middlewares=[guard(subnet)], client_max_size=384 * 1024)
    app[TAILNET_NAMES] = set()
    app.on_response_prepare.append(headers)
    app.on_startup.append(studio.start)
    app.on_cleanup.append(studio.close)

    async def static(request):
        return web.FileResponse(STATIC / (request.path[1:] or "index.html"))

    for path in ("/", "/app.js", "/style.css", "/studio.svg", "/mark.svg"):
        app.router.add_get(path, static)
    app.add_routes([
        web.get("/api/config", studio.config),
        web.get("/api/github", studio.github_list),
        web.get("/api/github/tree", studio.github_tree),
        web.post("/api/sessions/{sid}/git", studio.git_action),
        web.get("/api/sessions", studio.sessions),
        web.get("/api/sessions/{sid}", studio.detail),
        web.patch("/api/sessions/{sid}", studio.change),
        web.delete("/api/sessions/{sid}", studio.change),
        web.post("/api/turn", studio.submit),
        web.get("/api/sessions/{sid}/stream", studio.stream),
        web.get("/api/sessions/{sid}/background", studio.background_jobs),
        web.post("/api/sessions/{sid}/background", studio.background_jobs),
        web.post("/api/sessions/{sid}/stop", studio.stop),
    ])
    return app


async def serve(app, hosts, port, tailnet=False, find=tailscale, names=tailscale_names):
    """Serve the fixed addresses, and follow the Tailscale address as it comes and goes."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=3)
    await runner.setup()
    try:
        for host in hosts:
            await web.TCPSite(runner, host, port).start()
        site = bound = None
        while not stop.is_set():
            # The boot service starts before Tailscale, so keep looking for its address.
            addr = await asyncio.to_thread(find) if tailnet else None
            if addr != bound:
                if site:
                    await site.stop()
                    print(f"Tailscale address {bound} is gone.", flush=True)
                site = bound = None
                app[TAILNET_NAMES].clear()
                if addr:
                    site = web.TCPSite(runner, addr, port)
                    try:
                        await site.start()
                        bound = addr
                        print(f"Tailscale devices can open http://{addr}:{port}/ without sign-in.", flush=True)
                    except OSError:
                        await site.stop()
                        site = None
            if bound and not app[TAILNET_NAMES]:
                # MagicDNS can answer a little after the address appears, so retry until it does.
                found = await asyncio.to_thread(names)
                if found:
                    app[TAILNET_NAMES].update(found)
                    print(f"MagicDNS: http://{max(found, key=len)}:{port}/", flush=True)
            try:
                await asyncio.wait_for(stop.wait(), TAILNET_POLL if tailnet else None)
            except TimeoutError:
                pass
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lan", action="store_true", help="Also serve the first private en subnet")
    parser.add_argument("--tailscale", action="store_true", help="Also serve this Mac's Tailscale address")
    parser.add_argument("--port", type=int, default=8780)
    args = parser.parse_args()
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    lan, subnet = network() if args.lan else (None, None)
    hosts = ["127.0.0.1"] + ([lan] if lan else [])
    if lan:
        print(f"Devices on {subnet} share all sessions and enabled tools without sign-in.", flush=True)
        print(f"Open http://{lan}:{args.port}/ on the LAN.", flush=True)
    tailnet = args.tailscale or os.getenv("STUDIO_TAILSCALE") == "1"
    asyncio.run(serve(application(STATE, subnet), hosts, args.port, tailnet))

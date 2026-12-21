"""Keep a private OpenCode server alive while its shell services are running."""
import asyncio
import base64
import json
import secrets

from aiohttp import ClientError, ClientSession, ClientTimeout, web


class BackgroundWait:
    """Distinguish a finished reply from a build that still needs its result."""

    def __init__(self, session, jobs):
        self.session = session
        self.services = set(jobs)
        self.final = self.text = False

    def observe(self, record, answer):
        if record.get("sessionID") != self.session:
            return
        kind, part = record.get("type"), record.get("part") or {}
        if kind == "step_start":
            self.final = self.text = False
        elif kind == "text":
            self.text = bool(part.get("text") and answer)
        elif kind == "step_finish":
            self.final = self.text and part.get("reason") == "stop"
        elif kind == "tool_use" and part.get("tool") == "shell":
            state = part.get("state") or {}
            meta = state.get("metadata") or {}
            shell_id = (meta.get("metadata") or meta).get("shellID")
            # OpenCode also moves foreground commands to the background on
            # timeout. Keep waiting for their results and for subagents.
            if shell_id and (state.get("input") or {}).get("background") is True:
                self.services.add(shell_id)
        elif kind == "background_wait" and self.final:
            jobs = record.get("jobs") or []
            if jobs and all(j.get("kind") == "shell" and j.get("id") in self.services for j in jobs):
                return {j["id"] for j in jobs}


class Background:
    """One worker per LocalCode session and working directory, owned by the web app."""

    def __init__(self, workers, key, stack):
        self.workers = workers
        self.key = key
        self.stack = stack
        self.jobs = set()
        self.watcher = None
        self.begin()

    def begin(self):
        self.busy = True
        self.id = secrets.token_hex(16)

    def keep(self, server, port):
        self.server, self.port = server, port
        self.api = f"http://127.0.0.1:{port}/api"
        credentials = "opencode:" + self.env["OPENCODE_SERVER_PASSWORD"]
        self.headers = {"Authorization": "Basic " + base64.b64encode(credentials.encode()).decode()}
        self.stack = self.stack.pop_all()
        self.workers[self.key] = self
        self.watcher = asyncio.create_task(self.monitor())

    async def configure(self, env):
        # OpenCode automatically calls the model again when a background shell
        # exits, even after the CLI disconnects. Only forward model requests
        # during a user turn. Keep each provider's original fixed destination.
        self.client = await self.stack.enter_async_context(ClientSession(timeout=ClientTimeout(total=None)))
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        app = web.Application(client_max_size=16 * 1024 * 1024)
        prefix = "/" + secrets.token_urlsafe(32)
        for name, provider in config["providers"].items():
            url = provider["settings"]["baseURL"] + "/chat/completions"
            app.router.add_post(f"{prefix}/{name}/chat/completions", self.handler(url))
        runner = web.AppRunner(app, access_log=None, handler_cancellation=True, shutdown_timeout=1)
        await runner.setup()
        self.stack.push_async_callback(runner.cleanup)
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        for name, provider in config["providers"].items():
            provider["settings"]["baseURL"] = f"http://127.0.0.1:{runner.addresses[0][1]}{prefix}/{name}"
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(config)
        self.env = env

    def handler(self, url):
        async def forward(request):
            turn = self.id
            data = await request.read()
            if not self.busy or turn != self.id:
                raise web.HTTPBadRequest(text="LocalCode turn ended.")
            try:
                async with self.client.post(url, data=data, headers={"Content-Type": "application/json"},
                                            allow_redirects=False) as upstream:
                    result = web.StreamResponse(status=upstream.status)
                    result.headers["Content-Type"] = upstream.headers.get("Content-Type", "application/json")
                    await result.prepare(request)
                    async for chunk in upstream.content.iter_any():
                        await result.write(chunk)
                    return result
            except ClientError as exc:
                raise web.HTTPBadGateway(text="Local model unavailable.") from exc
        return forward

    async def interrupt(self):
        """Stop a follow-up without tearing down services from earlier turns."""
        self.busy = False
        try:
            async with self.client.post(f"{self.api}/session/ses_{self.key[0]}/interrupt",
                                        headers=self.headers, timeout=3, allow_redirects=False) as response:
                if 200 <= response.status < 300:
                    return
        except (ClientError, TimeoutError):
            pass
        await self.close()

    async def monitor(self):
        """Only track the jobs that held this CLI open. Old DB rows can be stale."""
        delay = 3
        while self.server.returncode is None:
            await asyncio.sleep(delay)
            if self.busy:
                continue
            turn = self.id
            try:
                async with self.client.get(f"{self.api}/experimental/job",
                                           params={"sessionID": "ses_" + self.key[0]}, headers=self.headers,
                                           timeout=4, allow_redirects=False) as response:
                    response.raise_for_status()
                    data = (await response.json())["data"]
                    running = {j["id"] for j in data if j["status"] == "running"}
            except (ClientError, TimeoutError, KeyError, TypeError, ValueError):
                delay = min(delay * 2, 60)
                continue
            delay = 3
            if not self.busy and self.id == turn:
                self.jobs.intersection_update(running)
                if not self.jobs:
                    break
        if not self.busy:
            await self.close()

    async def close(self):
        if self.workers.get(self.key) is self:
            del self.workers[self.key]
        self.busy = False
        if self.watcher and self.watcher is not asyncio.current_task():
            self.watcher.cancel()
            await asyncio.gather(self.watcher, return_exceptions=True)
        await self.stack.aclose()

#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp>=3.11,<4", "httpx>=0.27", "mcp>=2.3,<3", "markdown-it-py>=3,<5"]
# ///
"""Exercise the web harness with an isolated database and mock local services."""
import asyncio
import contextlib
import io
import ipaddress
import json
import logging
import os
import pwd
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(LOCAL_AGENT_ENV_FILE="/dev/null", STUDIO_DISCOVER="0", STUDIO_REPOS="", STUDIO_GITHUB_USER="", STUDIO_SHELL="0",
                  STUDIO_SHELL_LAN="", STUDIO_SHELL_TAILSCALE="0", STUDIO_TAILSCALE="0",
                  LOCAL_MODEL_GENERAL="mistral-5-nano", LOCAL_LLM_ENGINE="llama.cpp",
                  STUDIO_JEV_URL="http://127.0.0.1:8776", JEV_API_TOKEN="fake-jev-key",
                  LOCAL_LLM_BASE_URL="http://127.0.0.1:18947/v1", LOCAL_LLM_API_KEY="fake-key",
                  LOCAL_MODEL_CODER="mistral-5-nano", LOCAL_LLM_BASE_URL_CODER="",
                  LOCAL_MODEL_FAST="inkling-2-mini-metal", LOCAL_LLM_BASE_URL_FAST="http://127.0.0.1:8766/v1",
                  SEARXNG_URL="http://127.0.0.1:8888")
from studio import server
from studio.background import Background, BackgroundWait
from studio.server import agents
from studio.github import GitHub, GitError, origin_name
from studio.workspace import Workspace, WorkerError, capture, event

logging.disable(logging.INFO)


class TestLocalCode(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.model = "mistral-5-nano"
        self.calls = []
        self.ledger = self.enterContext(patch.object(agents.agent, "_ledger"))
        self.waiting = asyncio.Event()
        self.backend = httpx.AsyncClient(transport=httpx.MockTransport(self.respond))
        self.enterContext(patch.object(httpx, "AsyncClient", return_value=self.backend))
        self.web = TestClient(TestServer(server.application(self.path)))
        await self.web.start_server()
        self.addAsyncCleanup(self.web.close)

    async def respond(self, req):
        self.calls.append(req)
        if req.url.port == 8888:
            return httpx.Response(200, json={"results": [
                {"url": "javascript:evil()", "title": "unsafe"},
                {"url": "https://example.org/", "title": "First", "content": "web snippet"},
                {"url": "https://example.org/", "title": "Duplicate"}]})
        if req.url.port == 8776:
            if req.method == "POST":
                return httpx.Response(202, json={"id": "job-1", "status": "running"})
            return httpx.Response(200, json={"status": "completed", "result": {
                "page": {"url": "https://example.org/", "title": "Page", "text": "rendered content"}}})
        prompt = json.loads(req.content)["messages"][-1]["content"]
        if prompt == "long":
            self.waiting.set()
            await asyncio.Event().wait()
        if prompt == "offline":
            return httpx.Response(503, text="hidden backend detail")
        if req.url.port == 1999:
            return httpx.Response(200, text='{"text":"Relic"}\n{"done":true,"tokens":2,"finish":"stop"}\n')
        chunks = ["<thi", "nk>hidden", "</think>Use **Markdown**", " <script>alert(1)</script>"]
        lines = [{"choices": [{"delta": {"reasoning_content": "secret", "content": t}}]} for t in chunks]
        return httpx.Response(200, text="".join("data: " + json.dumps(v) + "\n\n" for v in lines) +
                              'data: {"choices":[],"usage":{"completion_tokens":5}}\n\ndata: [DONE]\n\n')

    async def send(self, prompt="Hello", status=202, **fields):
        req = dict(model=self.model, prompt=prompt)
        req.update(fields)
        response = await self.web.post("/api/turn", json=req)
        self.assertEqual(response.status, status, await response.text())
        if status == 202:
            return "/api/sessions/" + (await response.json())["id"]

    async def completed(self, url):
        response = await self.web.get(url + "/stream")
        self.assertIn('"done":true', await asyncio.wait_for(response.text(), 5))
        detail = await (await self.web.get(url)).json()
        self.assertFalse(detail["running"])
        return detail["turns"][-1]

    async def test_boundary(self):
        home = await self.web.get("/")
        self.assertEqual(home.status, 200)
        self.assertNotIn('type="password"', await home.text())
        self.assertIn("<title>LocalCode</title>", await home.text())
        self.assertIn("Mac Studio", await home.text())
        self.assertFalse((self.path / "access-key").exists())
        for header in [{"Host": "outside.example"}, {"Origin": "null"}, {"Origin": "https://example.org"}]:
            r = await self.web.get("/api/config", headers=header)
            self.assertEqual(r.status, 403)
        r = await self.web.get("/api/config")
        self.assertEqual(r.status, 200)
        self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])
        self.assertNotIn("fake-key", await r.text())
        self.assertNotIn("127.0.0.1", await r.text())
        self.assertEqual((await self.web.get("/access-key")).status, 404)
        self.assertEqual((await self.web.get("/api/sessions")).status, 200)
        await self.send(model="external/model", status=400)
        await self.send(prompt=[], status=400)
        await self.send(mode="agent", repo="/tmp", status=403)
        await self.send(mode="raw_shell", status=400)
        for url in ("file:///etc/passwd", "http://127.0.0.1", "https://user@example.org", "http://[::1]"):
            await self.send(mode="jev", url=url, status=400)
        with self.assertRaises(ValueError):
            agents.local("https://models.example.com")
        self.assertFalse(self.calls)

    async def test_session(self):
        url = await self.send()
        t = await self.completed(url)
        self.assertIn("<strong>Markdown</strong>", t["html"])
        for bad in ["<script>", "hidden", "secret"]:
            self.assertNotIn(bad, t["html"])
        self.assertEqual(t["tokens"], 5)
        self.ledger.assert_called_once()
        sid = url.split("/")[-1]
        await self.completed(await self.send("Continue", id=sid, model="qwen4-35b-a3b"))
        self.assertEqual(self.calls[-1].url.port, 18946)
        history = json.loads(self.calls[-1].content)["messages"]
        self.assertEqual(history[-2], {"role": "assistant", "content": t["answer"]})
        await self.web.patch(url, json={"title": "Saved"})
        listing = await (await self.web.get("/api/sessions")).json()
        self.assertEqual(listing[0]["title"], "Saved")
        await self.web.delete(url)
        self.assertEqual((await self.web.get(url)).status, 404)

    async def test_stop_and_busy(self):
        url = await self.send("long")
        await asyncio.wait_for(self.waiting.wait(), 2)
        await self.send(id=url.split("/")[-1], status=409)
        self.assertEqual((await self.web.delete(url)).status, 409)
        await self.web.post(url + "/stop")
        self.assertEqual((await self.completed(url))["error"], "Stopped")
        error = await self.completed(await self.send("offline"))
        self.assertIn("503", error["error"])
        self.assertNotIn("hidden backend", str(error))

    async def test_idle_stream_reconnect_and_stop(self):
        url = await self.send("long")
        await asyncio.wait_for(self.waiting.wait(), 2)
        with patch.object(server, "STREAM_KEEPALIVE", 0.02):
            response = await self.web.get(url + "/stream")
            self.assertIn("status", json.loads(await response.content.readline()))
            self.assertEqual(await asyncio.wait_for(response.content.readline(), 2), b"\n")
            response.close()
        self.assertTrue((await (await self.web.get(url)).json())["running"])
        self.assertEqual((await self.web.post(url + "/stop")).status, 200)
        self.assertEqual((await self.completed(url))["error"], "Stopped")

    @unittest.skipUnless(shutil.which("node"), "browser stream regression needs Node.js")
    def test_browser_keepalives(self):
        subprocess.run(["node", "tests/test_studio_stream.js"], cwd=ROOT, check=True)

    def test_background_wait_needs_a_final_reply_and_explicit_shell(self):
        wait = BackgroundWait("session", {"existing"})

        def observe(kind, **kw):
            return wait.observe(dict(type=kind, sessionID="session", **kw), "reply")

        shell = {"kind": "shell", "id": "existing"}
        observe("text", part={"text": "Progress"})
        observe("step_finish", part={"reason": "tool-calls"})
        self.assertIsNone(observe("background_wait", jobs=[shell]))
        observe("step_start")
        observe("step_finish", part={"reason": "stop"})
        self.assertIsNone(observe("background_wait", jobs=[shell]))
        observe("step_start")
        observe("text", part={"text": "Finished"})
        observe("step_finish", part={"reason": "stop"})
        self.assertIsNone(observe("background_wait", jobs=[shell, {"kind": "subagent", "id": "agent"}]))
        self.assertIsNone(observe("background_wait", jobs=[{"kind": "shell", "id": "auto"}]))
        self.assertIsNone(observe("background_wait", jobs=[]))
        self.assertEqual(observe("background_wait", jobs=[shell]), {"existing"})

    async def test_background_exit_cannot_start_another_model_turn(self):
        prompts = []

        async def model(request):
            prompts.append(await request.json())
            return web.Response(text="data: [DONE]\n\n", content_type="text/event-stream")

        app = web.Application()
        app.router.add_post("/v1/chat/completions", model)
        async with TestServer(app) as upstream, contextlib.AsyncExitStack() as stack:
            config = {"providers": {"local": {"settings": {"baseURL": str(upstream.make_url("/v1"))}}}}
            env = {"OPENCODE_CONFIG_CONTENT": json.dumps(config)}
            worker = Background({}, ("session", False), stack)
            await worker.configure(env)
            settings = json.loads(env["OPENCODE_CONFIG_CONTENT"])["providers"]["local"]["settings"]
            url = settings["baseURL"] + "/chat/completions"
            async with worker.client.post(url, json={"prompt": "start"}) as response:
                self.assertEqual(await response.text(), "data: [DONE]\n\n")
            worker.busy = False
            async with worker.client.post(url, json={"prompt": "job exited"}) as response:
                self.assertEqual(response.status, 400)
            worker.begin()
            async with worker.client.post(url, json={"prompt": "follow up"}) as response:
                self.assertEqual(response.status, 200)
        self.assertEqual(prompts, [{"prompt": "start"}, {"prompt": "follow up"}])

    async def test_background_service_releases_queue_and_accepts_followups(self):
        root = self.path.resolve()
        fake = root / "fake-worker"
        fake.write_text(f"""#!{sys.executable}
import json, os, sys, time
from pathlib import Path
if sys.argv[1] == "serve":
    Path("pid").write_text(str(os.getpid()))
    print("listening on http://127.0.0.1:1", flush=True)
    time.sleep(30)
else:
    sid = sys.argv[sys.argv.index("--session") + 1]
    def send(kind, **data):
        print(json.dumps(dict(type=kind, sessionID=sid, **data)), flush=True)
    if sys.argv[-1].endswith("start service"):
        send("tool_use", part=dict(tool="shell", state=dict(input=dict(background=True),
             metadata=dict(metadata=dict(shellID="service")))))
        send("step_start")
        send("text", part=dict(text="Ready"))
        send("step_finish", part=dict(reason="stop"))
        send("background_wait", jobs=[dict(kind="shell", id="service")])
        time.sleep(30)
    else:
        send("text", part=dict(text="Follow-up"))
""")
        fake.chmod(0o700)
        user = type("User", (), dict(pw_dir=str(root), pw_name="test", pw_shell="/bin/sh"))
        with (patch.dict(os.environ, STUDIO_SHELL="full"), patch("studio.workspace.shutil.which", return_value=str(fake)),
              patch.object(os, "geteuid", return_value=501), patch.object(pwd, "getpwuid", return_value=user)):
            async with TestClient(TestServer(server.application(root))) as app:
                async def prompt(text, sid=""):
                    data = dict(model=self.model, prompt=text, id=sid)
                    reply = await app.post("/api/turn", json=data)
                    sid = (await reply.json())["id"]
                    url = "/api/sessions/" + sid
                    stream = await app.get(url + "/stream")
                    await asyncio.wait_for(stream.read(), 4)
                    return await (await app.get(url)).json()

                first = await prompt("start service")
                self.assertFalse(first["running"])
                self.assertEqual(first["turns"][-1]["answer"], "Ready")
                pid = int((root / "pid").read_text())
                os.kill(pid, 0)
                sid = first["id"]
                url = "/api/sessions/" + sid
                self.assertEqual((await app.delete(url)).status, 409)
                again = await prompt("check", sid)
                self.assertEqual(again["turns"][-1]["answer"], "Follow-up")
                self.assertEqual(int((root / "pid").read_text()), pid)
                self.assertEqual((await prompt("another chat"))["turns"][-1]["answer"], "Follow-up")
                stale = await app.post(url + "/background", json={"stop": first["background"][0]["id"]})
                self.assertEqual(await stale.json(), again["background"])
                stop = await app.post(url + "/background", json={"stop": again["background"][0]["id"]})
                self.assertEqual(await stop.json(), [])
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
                self.assertEqual((await app.delete(url)).status, 200)

    async def test_long_opencode_run(self):
        job = Workspace(self.path.resolve(), self.path, "ab" * 16)
        loop = asyncio.get_running_loop()
        clock = loop.time

        async def invoke(binary, model, turn, usage, context):
            # Jump an hour while the model is silent. Give any pending deadline
            # time to fire and deliver cancellation, without a real hour's wait.
            with (patch.object(loop, "slow_callback_duration", 7200),
                  patch.object(loop, "time", side_effect=lambda: clock() + 3600)):
                await asyncio.sleep(0)
                await asyncio.sleep(0)
            usage["completion_tokens"] = 27
            turn["answer"] = "finished"

        turn = {"prompt": "long build", "repo": "project"}
        with (patch("studio.workspace.shutil.which", return_value="fake"),
              patch.object(job, "prepare"), patch.object(job, "invoke", invoke),
              patch.object(job, "changes", return_value="checked")):
            await job.run(self.model, turn)
        self.assertEqual(turn["answer"], "finished")
        self.assertEqual(turn["changes"], "checked")
        self.assertEqual(turn["tokens"], 27)

    async def test_startup_deadline_and_stop(self):
        job = Workspace(self.path.resolve(), None, "ef" * 16)
        job.work.mkdir(parents=True)
        fake = self.path / "fake"
        fake.write_text("""#!/bin/sh
echo $$ > "$1.pid"
if [ "$1" = serve ] && [ -e ready ]; then
  echo "listening on http://127.0.0.1:11111"
fi
exec sleep 30
""")
        fake.chmod(0o700)
        turn = dict(prompt="long task", answer="")
        with (patch("studio.workspace.shutil.which", return_value=str(fake)),
              patch.object(job, "prepare"), patch.object(job, "sandbox", return_value=[])):
            with patch("studio.workspace.STARTUP_SECONDS", 0.1):
                with self.assertRaisesRegex(WorkerError, "did not start"):
                    await job.run(self.model, turn)
            self.assertFalse((job.work / "run.pid").exists())
            (job.work / "ready").touch()
            task = asyncio.create_task(job.run(self.model, turn))
            try:
                async with asyncio.timeout(4):
                    while not (job.work / "run.pid").is_file():
                        await asyncio.sleep(0.01)
            finally:
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
            for child in ("serve", "run"):
                pid = int((job.work / (child + ".pid")).read_text())
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)

    async def test_resume_timed_out_worktree_once(self):
        with patch.object(agents, "repositories", return_value={"project": str(self.path)}):
            client = TestClient(TestServer(server.application(self.path.resolve())))
            await client.start_server()
            self.addAsyncCleanup(client.close)
        calls = []

        async def work(job, model, turn, context=""):
            calls.append((job.work, context))
            if len(calls) == 1:
                job.work.mkdir(parents=True)
                (job.work / ".git").touch()
                (job.work / "partial").write_text("saved")
                raise WorkerError(server.OLD_RUN_TIMEOUT)
            self.assertEqual((job.work / "partial").read_text(), "saved")
            turn.update(answer="finished")

        req = dict(mode="agent", repo="project", model=self.model, prompt="Fix the application")
        with patch.object(Workspace, "run", work):
            sid = (await (await client.post("/api/turn", json=req)).json())["id"]
            url = "/api/sessions/" + sid
            await (await client.get(url + "/stream")).read()
            last = (await (await client.get(url)).json())["turns"][-1]
            self.assertEqual(last["resume"], "1")
            req.update(id=sid, prompt="Continue", resume=last["resume"])
            self.assertEqual((await client.post("/api/turn", json=dict(req, resume="0"))).status, 409)
            self.assertEqual((await client.post("/api/turn", json=req)).status, 202)
            await (await client.get(url + "/stream")).read()
            self.assertEqual((await client.post("/api/turn", json=req)).status, 409)
            turns = (await (await client.get(url)).json())["turns"]
            self.assertEqual(turns[-1]["answer"], "finished")
            self.assertFalse(any("resume" in t for t in turns))
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0], calls[1][0])
            self.assertIn("Fix the application", calls[1][1])

    async def test_search(self):
        t = await self.completed(await self.send("topic", mode="search", model="inkling-2-mini-metal"))
        self.assertEqual(self.calls[0].url.params["q"], "topic")
        self.assertEqual(self.calls[-1].url.port, 8766)
        self.assertEqual(len(t["sources"]), 1)
        self.assertIn("web snippet", self.calls[-1].content.decode())

    async def test_jev(self):
        t = await self.completed(await self.send("Read", mode="jev", url="https://example.org"))
        self.assertEqual(t["job"], "job-1")
        self.assertEqual([c.method for c in self.calls], ["POST", "GET", "POST"])
        self.assertTrue(json.loads(self.calls[0].content)["isolate_browser"])
        self.assertEqual(self.calls[0].headers["Authorization"], "Bearer fake-jev-key")
        self.assertIn("rendered content", self.calls[-1].content.decode())
        self.assertNotIn("fake-jev-key", str(t))

    async def test_jev_stop(self):
        url = await self.send("Read", mode="jev", url="https://example.org")
        await self.web.post(url + "/stop")
        self.assertEqual((await self.completed(url))["error"], "Stopped")
        self.assertEqual(self.calls[-1].url.path, "/v1/jobs/job-1/cancel")

    async def test_relic(self):
        turn = dict(prompt="Hi", model="relic-y2k", mode="chat", answer="")
        await agents.generate(self.backend, {"relic": True, "url": agents.RELIC, "name": "Relic"}, [], turn)
        self.assertEqual(turn["answer"], "Relic")
        self.assertNotIn("Authorization", self.calls[0].headers)

    async def test_repo_list(self):
        root = self.path.resolve()
        one = root / "one"
        (one / ".git").mkdir(parents=True)
        two = root / "elsewhere" / "one"
        (two / ".git").mkdir(parents=True)
        with patch.object(agents.agent, "_check_allowed", side_effect=lambda path: path.resolve()), \
             patch.dict(os.environ, STUDIO_REPOS=f"{one}:{root / 'missing'}"):
            self.assertEqual(agents.repositories(), {"one": str(one)})
            os.environ["STUDIO_REPOS"] = f"{one}:{two}"
            with self.assertRaises(ValueError):
                agents.repositories()

    async def test_agent_api(self):
        directory = self.path.resolve()
        with patch.object(agents, "repositories", return_value={"one": "/one", "two": "/two"}):
            app = TestClient(TestServer(server.application(directory)))
            await app.start_server()
            self.addAsyncCleanup(app.close)
        runs = []

        async def fake(workspace, model, turn):
            runs.append((workspace.repo, workspace.work, model))
            turn.update(answer="Done", activity="$ test  [exit 0]", changes=" M example.py")

        request = dict(mode="agent", repo="one", model=self.model, prompt="Test", workspace="/other")
        with patch.object(Workspace, "run", fake):
            for _ in range(2):
                response = await app.post("/api/turn", json=request)
                self.assertEqual(response.status, 202)
                request["id"] = (await response.json())["id"]
                url = "/api/sessions/" + request["id"]
                await (await app.get(url + "/stream")).read()
                turn = (await (await app.get(url)).json())["turns"][-1]
                self.assertEqual(turn["workspace"], request["id"])
                self.assertEqual(turn["changes"], " M example.py")
            self.assertEqual(runs[0], runs[1])
            self.assertTrue(runs[0][1].is_relative_to(directory))
            self.assertEqual(runs[0][2], "studio-nano/mistral-5-nano")
            request["repo"] = "two"
            self.assertEqual((await app.post("/api/turn", json=request)).status, 409)
            request["repo"] = "../../example"
            self.assertEqual((await app.post("/api/turn", json=request)).status, 403)

    async def test_retired_brew_tool(self):
        await self.send("brew upgrade", mode="brew", status=400)
        self.assertEqual((await self.web.get("/api/brew/packages")).status, 404)
        home = await (await self.web.get("/")).text()
        self.assertNotIn('id="brew"', home)
        self.assertNotIn('id="shell"', home)
        script = await (await self.web.get("/app.js")).text()
        for old in ("Use Mac shell", 'button("Mac shell"', 'setMode("shell")', "Run on Mac"):
            self.assertNotIn(old, script)
        self.assertNotIn("brew", await (await self.web.get("/api/config")).json())

    async def test_tailscale_listener(self):
        ifconfig = ("lo0: flags=8049<UP> mtu 16384\n\tinet 127.0.0.1 netmask 0xff000000\n"
                    "en1: flags=8863<UP> mtu 1500\n\tinet 100.70.0.9 netmask 0xffffff00 broadcast 100.70.0.255\n"
                    "utun2: flags=8051<UP> mtu 1380\n\tinet 10.9.0.2 --> 10.9.0.2 netmask 0xffffffff\n"
                    "utun4: flags=8051<UP> mtu 1280\n\tinet 100.110.102.124 --> 100.110.102.124 netmask 0xffffffff\n")
        self.assertEqual(server.tailscale(ifconfig), "100.110.102.124")
        self.assertIsNone(server.tailscale(ifconfig.split("utun4")[0]))
        status = json.dumps({"Self": {"DNSName": "Studio.tail1234.ts.net."}})
        self.assertEqual(server.tailscale_names(status), {"studio.tail1234.ts.net", "studio"})
        for bad in ("", "{}", json.dumps({"Self": {"DNSName": ""}}), json.dumps({"Self": {"DNSName": "a b.example."}})):
            self.assertEqual(server.tailscale_names(bad), set())
        # Only the Tailscale listener answers to the MagicDNS name.
        names = {"studio.tail1234.ts.net", "studio"}
        self.assertEqual(server.allowed_hosts("100.110.102.124", 8780, names),
                         {"100.110.102.124:8780", "studio.tail1234.ts.net:8780", "studio:8780"})
        self.assertEqual(server.allowed_hosts("192.168.8.5", 8780, names), {"192.168.8.5:8780"})
        self.assertEqual(server.allowed_hosts("127.0.0.1", 8780, names), {"127.0.0.1:8780", "localhost:8780"})
        self.web.app[server.TAILNET_NAMES].update(names)
        named = {"Host": f"studio.tail1234.ts.net:{self.web.port}"}
        self.assertEqual((await self.web.get("/api/config", headers=named)).status, 403)
        lan = ipaddress.ip_network("192.168.8.0/24")
        for addr, remote, subnet, ok in [
                ("127.0.0.1", "127.0.0.1", None, True), ("127.0.0.1", "100.66.200.78", lan, False),
                ("192.168.8.5", "192.168.8.2", lan, True), ("192.168.8.5", "100.66.200.78", lan, False),
                ("192.168.8.5", "192.168.8.2", None, False),
                ("100.110.102.124", "100.66.200.78", lan, True), ("100.110.102.124", "100.66.200.78", None, True),
                ("100.110.102.124", "192.168.8.2", lan, False), ("100.110.102.124", "8.8.8.8", lan, False)]:
            self.assertEqual(server.allowed_peer(addr, remote, subnet), ok, (addr, remote))
        # The listener follows the address: absent at boot, present after login, then gone again.
        seen = iter([None, "127.0.0.1", "127.0.0.1", None])
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]

        async def reachable():
            try:
                _, writer = await asyncio.open_connection("127.0.0.1", port)
            except OSError:
                return False
            writer.close()
            return True

        with patch.object(server, "TAILNET_POLL", 0.2), contextlib.redirect_stdout(io.StringIO()) as out:
            task = asyncio.create_task(server.serve(
                server.application(self.path.resolve()), [], port, True, lambda: next(seen, None), set))
            self.addAsyncCleanup(asyncio.gather, task, return_exceptions=True)
            self.addCleanup(task.cancel)
            await asyncio.sleep(0.1)
            self.assertFalse(await reachable())
            await asyncio.sleep(0.3)
            self.assertTrue(await reachable())
            await asyncio.sleep(0.6)
            self.assertFalse(await reachable())
        self.assertIn(f"http://127.0.0.1:{port}/", out.getvalue())
        self.assertIn("is gone", out.getvalue())

    async def test_tailscale_full_shell(self):
        local, phone = "100.110.102.124", "100.66.200.78"
        name = "studio.tail1234.ts.net"
        netmap = {"BackendState": "Running", "Self": {"TailscaleIPs": [local]},
                  "Peer": {"other": {}, "mobile": {"TailscaleIPs": [phone]}}}
        transport = Mock()
        transport.get_extra_info.return_value = (local, 8780)
        self.web.app[server.TAILNET_NAMES].update({name, "studio"})

        def request(host, *, remote=phone, origin=True):
            headers = {"Host": host + ":8780"}
            if origin:
                headers["Origin"] = "http://" + headers["Host"]
            req = make_mocked_request("POST", "/api/turn", headers=headers, app=self.web.app, transport=transport)
            return req.clone(remote=remote)

        user = pwd.getpwuid(os.geteuid())
        with (patch.dict(os.environ, STUDIO_SHELL="full", STUDIO_SHELL_TAILSCALE="1"),
              patch.object(os, "geteuid", return_value=501), patch.object(pwd, "getpwuid", return_value=user),
              patch.object(server, "tailscale_status", return_value=netmap) as status,
              patch.object(Workspace, "run", autospec=True) as run):
            service = server.LocalCode(self.path.resolve())
            await service.start(None)
            self.addAsyncCleanup(service.close, None)
            check = server.guard(None)
            sid = ""
            for host, model in [(local, self.model), (name, "qwen4-35b-a3b"), ("studio", self.model)]:
                config = json.loads((await check(request(host), service.config)).text)
                self.assertEqual(config["account"], user.pw_name)
                data = dict(prompt="id -un", model=model, id=sid, shellUser="root")
                with patch.object(server, "body", return_value=data):
                    reply = await check(request(host), service.submit)
                sid = json.loads(reply.text)["id"]
                await asyncio.wait_for(service.active[sid][0], 3)
                job, _, turn, _ = run.await_args.args
                self.assertTrue(job.full_shell)
                self.assertEqual(turn["shellUser"], user.pw_name)
                self.assertEqual(turn["shell"], sid)
                self.assertEqual(job.home, Path(user.pw_dir))
            self.assertEqual(run.await_count, 3)
            self.assertTrue(server.tailscale_connection(local, local))
            self.assertFalse(server.tailscale_connection("100.70.0.9", phone))
            for bad in [request(name, remote="192.168.1.1"), request("wrong.example"), request(name, origin=False)]:
                with patch.object(server, "body", return_value=data), self.assertRaises(web.HTTPForbidden):
                    await check(bad, service.submit)
            for remote, snapshot in [("100.66.200.79", netmap), (phone, {}), (phone, dict(netmap, BackendState="Stopped")),
                                     (phone, dict(netmap, Peer={"malformed": {"TailscaleIPs": phone}}))]:
                status.return_value = snapshot
                with patch.object(server, "body", return_value=data), self.assertRaises(web.HTTPServiceUnavailable):
                    await check(request(name, remote=remote), service.submit)
            self.assertEqual(run.await_count, 3)

    async def test_full_shell_access(self):
        # Use a test identity so these checks can also run in a root-owned CI container.
        user = pwd.getpwuid(os.geteuid())
        with (patch.dict(os.environ, STUDIO_SHELL="full", STUDIO_SHELL_LAN="192.168.9.0/24"),
              patch.object(os, "geteuid", return_value=501),
              patch.object(pwd, "getpwuid", return_value=user)):
            server_state = server.LocalCode(self.path.resolve(), ipaddress.ip_network("192.168.8.0/24"))
            self.addCleanup(server_state.db.close)
            peer = type("Peer", (), {"remote": "192.168.8.2"})()
            self.assertFalse(await server_state.shell_enabled(peer))
            trusted = server.LocalCode(self.path.resolve(), ipaddress.ip_network("192.168.9.0/24"))
            self.addCleanup(trusted.db.close)
            peer.remote = "192.168.9.2"
            self.assertTrue(await trusted.shell_enabled(peer))
            peer.remote = "100.66.200.78"
            self.assertFalse(await trusted.shell_enabled(peer))
            peer.remote = "127.0.0.1"
            self.assertTrue(await server_state.shell_enabled(peer))
            with patch.object(os, "geteuid", return_value=0):
                self.assertFalse(await server_state.shell_enabled(peer))
            app = TestClient(TestServer(server.application(self.path.resolve(), ipaddress.ip_network("192.168.9.0/24"))))
            await app.start_server()
            self.addAsyncCleanup(app.close)
            config = await (await app.get("/api/config")).json()
            self.assertNotIn("shell", config)
            self.assertEqual(config["account"], user.pw_name)
            req = dict(model=self.model, prompt="brew --version", shellUser="someone-else",
                       repo="/tmp", home="/tmp", shell="/bin/false")
            with patch.object(Workspace, "run", autospec=True) as worker:
                response = await app.post("/api/turn", json=req)
                self.assertEqual(response.status, 202)
                sid = (await response.json())["id"]
                await (await app.get("/api/sessions/" + sid + "/stream")).read()
                job, _, turn, context = worker.await_args.args
                self.assertTrue(job.full_shell)
                self.assertIsNone(job.repo)
                self.assertEqual(job.home, Path(user.pw_dir))
                self.assertEqual(job.env["HOME"], user.pw_dir)
                self.assertEqual(job.env["SHELL"], user.pw_shell or "/bin/zsh")
                self.assertEqual(job.env["USER"], user.pw_name)
                self.assertEqual(job.work, job.home)
                self.assertNotIn("JEV_API_TOKEN", job.env)
                self.assertIn(sid, job.env["OPENCODE_DB"])
                self.assertEqual(turn["mode"], "chat")
                self.assertEqual(turn["shellUser"], user.pw_name)
                self.assertNotIn("brew", turn)
                self.assertIn("Current request", context)
            project = Workspace(self.path.resolve(), self.path, sid, full_shell=True)
            self.assertEqual(project.env["HOME"], job.env["HOME"])
            self.assertNotEqual(project.env["OPENCODE_DB"], job.env["OPENCODE_DB"])
            self.assertEqual(project.work, self.path.resolve() / "worktrees" / sid / "checkout")
            with patch.object(os, "geteuid", return_value=0), self.assertRaises(WorkerError):
                Workspace(self.path.resolve(), None, sid, full_shell=True)

    async def test_helper_failure_preserves_work(self):
        async def tool(workspace, model, turn, context):
            turn.update(answer="Changed one file", tokens=11)
            self.assertEqual(server.LocalCode.live_answer(turn), "")

        turn = dict(prompt="Edit", mode="chat", shell="ed" * 16, shellUser="user",
                    model="speaker", helper="Local agent", answer="")
        model = dict(worker="local/model", name="Speaker")
        with (patch.object(Workspace, "run", tool), patch.object(os, "geteuid", return_value=os.getuid() or 1),
              patch.object(agents, "generate", side_effect=agents.Failure("offline"))):
            await agents.run(self.backend, model, [], turn, {}, self.path.resolve(), None)
        self.assertEqual(turn["answer"], "Changed one file")
        self.assertIn("could not finish", turn["error"])
        self.assertEqual(turn["tokens"], 11)
        self.assertNotIn("localResult", turn)

    @unittest.skipIf(os.geteuid() == 0, "host shell cannot run as root")
    async def test_host_and_worker_separation(self):
        root, sid = self.path.resolve(), "cc" * 16
        host = Workspace(root, None, sid, full_shell=True)
        limited = Workspace(root, None, sid)
        self.assertNotEqual(host.base, limited.base)
        self.assertNotIn("OPENCODE_CONFIG_CONTENT", limited.env)
        self.assertIn("OPENCODE_CONFIG", limited.env)
        self.assertNotIn("OPENCODE_CONFIG", host.env)
        config = json.loads(host.env["OPENCODE_CONFIG_CONTENT"])
        self.assertTrue(config["providers"])
        self.assertEqual(config["permissions"], [{"action": "*", "resource": "*", "effect": "allow"}])
        with patch("studio.workspace.SANDBOX", "/no-sandbox-exec"):
            await host.prepare()
            with self.assertRaises(WorkerError):
                await limited.prepare()
        # Exercise both the server and CLI launch without running a model or sudo.
        fake = root / "fake-opencode"
        fake.write_text("""#!/bin/sh
case "$1" in
  serve) echo "listening on http://127.0.0.1:11111"; exec sleep 10 ;;
  run) test "$HOME" = "$PWD" && echo '{"type":"text","part":{"text":"done"}}' ;;
esac
""")
        fake.chmod(0o700)
        with patch.object(Workspace, "sandbox", side_effect=AssertionError("unexpected sandbox")):
            turn = {"prompt": "show version", "answer": ""}
            await host.invoke(str(fake), self.model, turn, {}, "")
            self.assertEqual(turn["answer"], "done")

    async def test_all_prompt_routes(self):
        user = pwd.getpwuid(os.geteuid())
        tools = agents.configured_models()
        tools["speaker"] = dict(name="Speaker", relic=True, url=agents.RELIC)
        calls = []

        async def worker(workspace, model, turn, context=""):
            calls.append((workspace, model, turn["mode"], context))
            turn.update(answer="local evidence", activity="$ id  [exit 0]", tokens=5)

        async def discover(_):
            return tools

        with (patch.dict(os.environ, STUDIO_SHELL="full"), patch.object(os, "geteuid", return_value=501),
              patch.object(pwd, "getpwuid", return_value=user), patch.object(agents, "discover", discover),
              patch.object(agents, "repositories", return_value={"sample": "/sample"}),
              patch.object(Workspace, "run", worker)):
            client = TestClient(TestServer(server.application(self.path.resolve())))
            await client.start_server()
            self.addAsyncCleanup(client.close)
            config = await (await client.get("/api/config")).json()
            self.assertEqual(config["helper"], "Mistral 5 Nano")
            for mode, name in [("chat", self.model), ("agent", self.model), ("search", self.model),
                               ("jev", self.model), ("chat", "speaker"), ("agent", "speaker")]:
                req = dict(mode=mode, model=name, prompt="test", url="https://example.org", repo="sample")
                reply = await client.post("/api/turn", json=req)
                self.assertEqual(reply.status, 202)
                url = "/api/sessions/" + (await reply.json())["id"]
                await (await client.get(url + "/stream")).read()
                turn = (await (await client.get(url)).json())["turns"][-1]
                self.assertNotIn("error", turn)
                job, worker_id, tool_mode, context = calls[-1]
                self.assertTrue(job.full_shell)
                self.assertEqual(job.repo, Path("/sample") if mode == "agent" else None)
                self.assertEqual(tool_mode, mode)
                self.assertEqual(worker_id, "studio-nano/mistral-5-nano")
                self.assertNotIn("localResult", turn)
                if name == "speaker":
                    self.assertEqual(turn["helper"], "Mistral 5 Nano")
                    self.assertEqual(turn["answer"], "Relic")
                if name == "speaker" or mode in ("search", "jev"):
                    self.assertIn("local evidence", self.calls[-1].content.decode())
                if mode in ("search", "jev"):
                    snippet = turn["sources"][0]["snippet"]
                    self.assertNotIn(snippet, context)
                    self.assertIn(snippet, self.calls[-1].content.decode())
            self.assertEqual(len(calls), 6)

    async def test_shell_mode(self):
        await self.send(mode="shell", status=403)
        with patch.dict(os.environ, STUDIO_SHELL="1"):
            app = TestClient(TestServer(server.application(self.path.resolve())))
            await app.start_server()
            self.addAsyncCleanup(app.close)
        self.assertEqual((await (await app.get("/api/config")).json())["account"], "")
        jobs = []

        async def shell(workspace, model, turn, context):
            self.assertIsNone(workspace.repo)
            self.assertFalse(workspace.full_shell)
            self.assertIn("Current request", context)
            jobs.append(workspace.work)
            turn.update(answer="arm64", activity="$ uname -m  [exit 0]")

        req = dict(model=self.model, prompt="Check the processor", repo="../../other", shell="/tmp", shellUser="admin")
        with patch.object(Workspace, "run", shell):
            for _ in range(2):
                response = await app.post("/api/turn", json=req)
                self.assertEqual(response.status, 202)
                req["id"] = (await response.json())["id"]
                url = "/api/sessions/" + req["id"]
                await (await app.get(url + "/stream")).read()
                turn = (await (await app.get(url)).json())["turns"][-1]
                self.assertEqual(turn["shell"], req["id"])
                self.assertNotIn("workspace", turn)
                self.assertNotIn("repo", turn)
                self.assertIn("exit 0", turn["activity"])
            self.assertEqual(jobs[0], jobs[1])
            self.assertEqual(jobs[0], self.path.resolve() / "shells" / req["id"] / "work")
            self.assertEqual((await app.post(url + "/git", json={})).status, 403)

    async def test_release_check(self):
        calls = []

        def release(request):
            calls.append(str(request.url))
            return httpx.Response(200, json={"tag_name": "v2.3.4"})

        turn = dict(prompt="Is my OpenCode installation at the latest version?")
        self.backend._transport = httpx.MockTransport(release)
        info = await agents.shell_context(self.backend, [], turn)
        self.assertEqual(calls, ["https://api.github.com/repos/anomalyco/opencode/releases/latest"])
        self.assertIn("v2.3.4", info)
        self.assertIn("v2.3.4", turn["activity"])
        await agents.shell_context(self.backend, [], dict(prompt="Show OS version"))
        self.assertEqual(len(calls), 1)

    @unittest.skipUnless(sys.platform == "darwin", "macOS sandbox")
    async def test_mac_shell(self):
        root = self.path.resolve()
        job = Workspace(root, None, "aa" * 16)
        (root / "private").write_text("test")
        await job.prepare()
        rc, out = await capture([*job.sandbox(), "/bin/bash", "-c",
                                 "uname -m && sw_vers && touch local && ! touch ../escape && ! cat ../../../private"],
                                job.work, job.env)
        self.assertEqual(rc, 0, out)
        self.assertIn("ProductVersion", out)
        self.assertTrue((job.work / "local").exists())
        self.assertFalse((job.base / "escape").exists())

    async def test_github_catalog(self):
        github = GitHub(self.path)
        github.user = "owner"
        item = {"id": 123, "full_name": "owner/private", "default_branch": "main",
                "archived": False, "private": True, "push": True}
        other = dict(item, full_name="someone-else/other")
        with patch.object(github, "command", side_effect=["owner\n", json.dumps(item) + "\n" + json.dumps(other)]) as run:
            self.assertEqual(await github.catalog(), {"owner/private": item})
            self.assertIn("--paginate", run.call_args.args[0])
            with self.assertRaises(GitError):
                await github.lookup("someone-else/other")
        with patch.object(github, "command", return_value="wrong"):
            with self.assertRaises(GitError):
                await github.catalog(refresh=True)
        for url in ("https://github.com/owner/test.git", "git@github.com:owner/test.git"):
            self.assertEqual(origin_name(url), "owner/test")
        for url in ("https://github.com.evil/owner/test", "https://github.com/owner/test\nother",
                    "https://user:secret@github.com/owner/repo", "file:///tmp/demo"):
            self.assertEqual(origin_name(url), "")

    @unittest.skipUnless(sys.platform == "darwin", "macOS sandbox")
    async def test_github_workflow(self):
        root = self.path.resolve()
        repo, remote = root / "sample", root / "remote.git"
        repo.mkdir()

        def git(*args):
            return subprocess.check_output(["git", "-c", "core.hooksPath=/dev/null", *args],
                                           cwd=repo, text=True).strip()

        git("init", "-q", "-b", "main")
        git("init", "--bare", "-q", str(remote))
        git("remote", "add", "origin", "https://github.com/owner/sample.git")
        (repo / "hello").write_text("hi\n")
        (repo / "link").symlink_to("/nonexistent")
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "initial")
        git("update-ref", "refs/remotes/origin/main", "HEAD")
        github = GitHub(root)
        github.user = "owner"
        github.root.mkdir()
        item = dict(full_name="owner/sample", default_branch="main", push=True, archived=False)
        directory = root / "web"
        directory.mkdir()
        with (patch.object(server, "GitHub", return_value=github),
              patch.object(agents, "repositories", return_value={"sample": str(repo)}),
              patch.object(github, "catalog", return_value={"owner/sample": item}),
              patch.object(github, "push_branches", return_value=["main", "feature/version"]),
              patch.object(github, "checkout", return_value=repo)):
            client = TestClient(TestServer(server.application(directory)))
            await client.start_server()
            self.addAsyncCleanup(client.close)
            api = "/api/github/tree"
            query = {"repo": "owner/sample", "branch": "main"}
            tree = await (await client.get(api, params=query)).json()
            self.assertEqual(tree["branches"], ["main"])
            query["path"] = "link"
            self.assertEqual((await (await client.get(api, params=query)).json())["text"], "/nonexistent")
            query["path"] = "../foo"
            self.assertEqual((await client.get(api, params=query)).status, 409)
            query.update(path="hello", download="1")
            self.assertEqual(await (await client.get(api, params=query)).read(), b"hi\n")

            async def edit(workspace, model, turn):
                await workspace.prepare()
                (workspace.work / "hello").write_text("world\n")
                (workspace.work / "new").write_text("new file\n")
                turn.update(branch=workspace.branch, workdir=str(workspace.work), changes=await workspace.changes())

            with patch.object(Workspace, "run", edit):
                response = await client.post("/api/turn", json=dict(model=self.model, mode="agent",
                                             repo="owner/sample", prompt="Update hello"))
                sid = (await response.json())["id"]
                endpoint = "/api/sessions/" + sid
                await (await client.get(endpoint + "/stream")).read()
                turn = (await (await client.get(endpoint)).json())["turns"][0]
                self.assertEqual(turn["ref"], "main")
                self.assertIn("+world", turn["changes"])
            job = Workspace(directory, repo, sid)
            self.assertEqual(await github.destination(job, "sample"), "owner/sample")
            url = endpoint + "/git"
            review = await (await client.post(url, json={})).json()
            self.assertIn("+new file", review["diff"])
            self.assertEqual(review["push_branch"], "main")
            self.assertEqual(review["branches"], ["main", "feature/version"])
            req = dict(action="publish", version=review["version"], message="Change hello", target="other/repo")
            self.assertEqual((await client.post(url, json=req)).status, 409)
            req["target"] = "owner/sample"
            for bad in ("+refs/heads/main", "refs/heads/main", "main:other", "bad..branch", "HEAD", "-f", ""):
                self.assertEqual((await client.post(url, json=dict(req, push_branch=bad))).status, 409)
            self.assertEqual(git("rev-parse", job.branch), review["head"])
            (job.work / "new").write_text("changed after review")
            self.assertEqual((await client.post(url, json=req)).status, 409)
            req["version"] = (await (await client.post(url, json={})).json())["version"]
            with patch.object(github, "push", side_effect=GitError("offline")):
                save = await (await client.post(url, json=req)).json()
                self.assertEqual(save["error"], "offline")
            self.assertEqual(git("rev-parse", job.branch), save["head"])
            self.assertEqual(git("show", "main:hello"), "hi")
            self.assertEqual(git("show", job.branch + ":hello"), "world")
            review = await (await client.post(url, json={})).json()
            self.assertFalse(review["changed"])
            self.assertEqual(review["last"], save)

            original = github.command
            async def local_push(command, cwd, error, env=None, **kwargs):
                if "push" in command:
                    self.assertEqual(command[-2], "https://github.com/owner/sample.git")
                    self.assertEqual(command[-1], save["head"] + ":refs/heads/" + req.get("push_branch", "main"))
                    self.assertNotIn("--force", command)
                    command[-2] = str(remote)
                    env = dict(env, GIT_ALLOW_PROTOCOL="file")
                return await original(command, cwd, error, env, **kwargs)

            with patch.object(github, "command", side_effect=local_push):
                req.update(action="push", version=review["version"])
                saved = await (await client.post(url, json=req)).json()
                self.assertTrue(saved["pushed"])
                self.assertEqual(saved["push_branch"], "main")
                self.assertEqual(git("--git-dir", str(remote), "rev-parse", "main"), save["head"])
                req["push_branch"] = "feature/version"
                pushed = await (await client.post(url, json=req)).json()
                self.assertTrue(pushed["pushed"])
                self.assertEqual(git("--git-dir", str(remote), "rev-parse", "feature/version"), save["head"])
                self.assertEqual(git("show", "main:hello"), "hi")
                # A remote update must survive a stale re-publish from this session.
                other = git("--git-dir", str(remote), "-c", "user.name=Test", "-c", "user.email=test@example.org",
                            "commit-tree", "main^{tree}", "-p", "main", "-m", "New remote commit")
                git("--git-dir", str(remote), "update-ref", "refs/heads/main", other)
                req["push_branch"] = "main"
                refused = await (await client.post(url, json=req)).json()
                self.assertFalse(refused["pushed"])
                self.assertIn("failed", refused["error"])
                self.assertEqual(git("--git-dir", str(remote), "rev-parse", "main"), other)

    async def test_events(self):
        turn = dict(workdir="/work")
        state = {"status": "completed", "input": {"command": "make test"},
                 "metadata": {"metadata": {"exit": 2}}, "output": "failed"}
        event(turn, {"type": "tool_use", "part": {"tool": "shell", "state": state}}, {})
        self.assertIn("make test  [exit 2]", turn["activity"])
        self.assertIn("failed", turn["activity"])
        with self.assertRaises(WorkerError):
            event(turn, {"type": "error", "error": {"message": "Model offline"}}, {})
        with self.assertRaises(WorkerError):
            Workspace(self.path, self.path, "../../untrusted")

    @unittest.skipUnless(sys.platform == "darwin", "macOS sandbox")
    async def test_sandbox_and_diff(self):
        root = self.path.resolve()
        repo = root / "sample"
        repo.mkdir()
        (repo / "file").write_text("old\n")
        for args in (["init", "-q"], ["add", "file"],
                     ["-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "initial"]):
            subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=repo, check=True)
        job = Workspace(root, repo, "ab" * 16)
        await job.prepare()
        rc, out = await capture([*job.sandbox(), "/bin/bash", "-c",
                                 "echo new > file && echo hello > added && ! touch ../escape && "
                                 "! touch .git && ! touch \"$1/.git/escape\" && ! cat \"$1/file\"",
                                 "test-worker", str(repo)],
                                job.work, job.env)
        self.assertEqual(rc, 0, out)
        self.assertFalse((job.base / "escape").exists())
        self.assertFalse((repo / ".git" / "escape").exists())
        self.assertEqual((repo / "file").read_text(), "old\n")
        await job.prepare()
        diff = await job.changes()
        self.assertIn("+new", diff)
        self.assertIn("+hello", diff)


if __name__ == "__main__":
    unittest.main()

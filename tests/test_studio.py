#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["aiohttp>=3.11,<4", "httpx>=0.27", "mcp>=2.3,<3", "markdown-it-py>=3,<5"]
# ///
"""Exercise the web harness with an isolated database and mock local services."""
import asyncio
import json
import logging
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.update(LOCAL_AGENT_ENV_FILE="/dev/null", STUDIO_DISCOVER="0", STUDIO_REPOS="",
                  LOCAL_MODEL_GENERAL="mistral-5-nano", LOCAL_LLM_ENGINE="llama.cpp",
                  STUDIO_JEV_URL="http://127.0.0.1:8776", JEV_API_TOKEN="fake-jev-key",
                  LOCAL_LLM_BASE_URL="http://127.0.0.1:18947/v1", LOCAL_LLM_API_KEY="fake-key",
                  LOCAL_MODEL_CODER="mistral-5-nano", LOCAL_LLM_BASE_URL_CODER="",
                  LOCAL_MODEL_FAST="inkling-2-mini-metal", LOCAL_LLM_BASE_URL_FAST="http://127.0.0.1:8766/v1",
                  SEARXNG_URL="http://127.0.0.1:8888")
from studio import server
from studio.server import agents
from studio.workspace import Workspace, WorkerError, capture, event

logging.disable(logging.INFO)


class TestStudio(unittest.IsolatedAsyncioTestCase):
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
        await self.send(mode="shell", status=400)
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

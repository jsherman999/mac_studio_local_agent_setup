"""Offline checks for the two install paths. Never touch the real HOME or launchd."""
import hashlib
import json
import os
import plistlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import studio_models as models


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        binary = self.home / ".local/bin/opencode"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\necho opencode v2.2.5\n")
        binary.chmod(0o700)

    def render(self, profile):
        dest = self.home / ".config/opencode/opencode.json"
        env = dict(HOME=str(self.home), PATH=os.environ["PATH"], ENV_TEMPLATE="config/" + profile)
        subprocess.run(["bash", "scripts/30-opencode.sh"], cwd=ROOT, env=env, check=True,
                       stdout=subprocess.PIPE)
        return json.loads(dest.read_text())

    def test_search_probe_validates_results_and_stays_local(self):
        curl = self.home / ".local/bin/curl"
        curl.write_text('#!/bin/sh\necho "$BODY"\n')
        curl.chmod(0o700)
        def probe(body, url="http://127.0.0.1:8888"):
            env = dict(os.environ, PATH=f"{curl.parent}:{os.environ['PATH']}", BODY=body)
            return subprocess.run(["bash", "scripts/check-search.sh", url], cwd=ROOT, env=env,
                                  capture_output=True).returncode
        self.assertEqual(probe('{"results":[{"url":"https://example.org/"}]}'), 0)
        self.assertEqual(probe('{"results":[]}'), 0)
        for invalid in ["<html>offline</html>", "{}", '{"results":[{}]}']:
            self.assertNotEqual(probe(invalid), 0)
        self.assertNotEqual(probe('{"results":[]}', "http://example.org:8888"), 0)

    def test_studio(self):
        d = self.render("local-agent.env.example")
        self.assertEqual(d["model"], "studio-nano/mistral-5-nano")
        self.assertEqual(d["agents"]["title"]["model"], "qwen4/qwen4-35b-a3b")
        self.assertEqual(set(d["providers"]), {"studio-nano", "qwen4", "inkling"})
        for name, port, ctx in [("studio-nano", 18947, 65536), ("qwen4", 18946, 65536),
                                ("inkling", 8766, 131072)]:
            p = d["providers"][name]
            self.assertEqual(p["settings"]["baseURL"], f"http://127.0.0.1:{port}/v1")
            self.assertEqual(next(iter(p["models"].values()))["limit"]["context"], ctx)
        self.assertEqual(d, self.render("local-agent.env.example"))

    def test_existing_opencode(self):
        dest = self.home / ".config/opencode/opencode.json"
        dest.parent.mkdir(parents=True)
        dest.write_text(json.dumps(dict(providers={"other": {"apiKey": "private"}},
                                        permissions=[{"effect": "deny"}])))
        d = self.render("local-agent.env.example")
        self.assertEqual(d["providers"]["other"], {"apiKey": "private"})
        self.assertEqual(d["permissions"], [{"effect": "deny"}])
        self.assertEqual(dest.stat().st_mode & 0o077, 0)

    def test_mini(self):
        d = self.render("local-agent.mini-24gb.env.example")
        self.assertEqual(set(d["providers"]), {"lmstudio"})
        self.assertEqual(d["model"], "lmstudio/qwen/qwen3.5-9b")
        self.assertEqual(d["providers"]["lmstudio"]["settings"]["baseURL"],
                         "http://127.0.0.1:1234/v1")
        self.assertEqual(set(d["providers"]["lmstudio"]["models"]),
                         {"qwen/qwen3.5-9b", "openai/gpt-oss-20b"})

    def test_launcher_paths_and_args(self):
        for (dest, version, _, _, _, weights), label, name, port in zip(models.SERVERS,
                ["com.local-agent.mistral-5-nano", "com.nightelves.qwen4"],
                ["nano", "qwen4"], [18947, 18946]):
            text = (ROOT / f"config/launchd/{label}.plist").read_text()
            plist = plistlib.loads(text.replace("__HOME__", str(Path.home())).encode())
            self.assertEqual(Path(plist["ProgramArguments"][1]).parent, dest)
            self.assertEqual(plist["Label"], label)
            self.assertTrue(plist["KeepAlive"] and plist["RunAtLoad"])
            script = (ROOT / f"scripts/launchd/{name}-start.sh").read_text()
            self.assertIn(f"--host 127.0.0.1 --port {port}", script)
            self.assertIn("--ctx-size 65536 --parallel 1", script)
            self.assertIn(f"llama-{version}/llama-server", script)
            for file, _, _ in weights:
                self.assertIn(file, script)

    def test_partial_resume_and_bad_digest(self):
        data = bytes(range(53))
        path = self.home / "model.gguf"
        path.with_suffix(".gguf.partial").write_bytes(data[:3])
        def piece(url, start, end, dest):
            self.assertGreaterEqual(start, 3)
            dest.write_bytes(data[start:end])
            return dest
        with patch.object(models, "CHUNK", 5), patch.object(models, "piece", piece):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                models.fetch("unused", path, "wrong", len(data))
            self.assertFalse(path.exists())
            models.fetch("unused", path, hashlib.sha256(data).hexdigest(), len(data))
            self.assertEqual(path.read_bytes(), data)


if __name__ == "__main__":
    unittest.main()

"""Run OpenCode v2 inside a session-specific, sandboxed macOS worktree."""
import asyncio
import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import sys
import time
from pathlib import Path

from mcp_server import local_agent_mcp as agent

PROFILE = Path(__file__).with_name("worker.sb")
CONFIG = PROFILE.parents[1] / "config/opencode.json"
SANDBOX = "/usr/bin/sandbox-exec"
GIT = ["git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false"]
SHELL_INSTRUCTIONS = (
    "You are LocalCode's Mac shell assistant. You have a real shell tool on the user's Mac Studio. "
    "Use it for system questions. Run commands yourself before answering. Do not just give instructions. "
    "Inspect installed software, /Applications, Homebrew, versions and system resources as needed. "
    "Examples: sw_vers, uname -m, sysctl -n hw.memsize, df -h /, command -v opencode, "
    "opencode --version, brew list --versions, pgrep -l, lsof. Use pgrep instead of setuid ps. "
    "For OpenCode v2 checks run 'opencode --version' and 'brew list --versions opencode-v2' "
    "because the formula name can differ from the executable. Verify before describing the installation. "
    "The current folder and HOME are isolated per session. Other personal files, privileged actions, "
    "and internet access from the shell are restricted. Do not attempt to bypass those limits. "
    "Report observed output and any failures. For repo edits suggest LocalCode's Code in repo. "
    "Do not install or change software in response to version checks. For Homebrew upgrades, "
    "direct the user to LocalCode's Homebrew tool. The model sandbox cannot update Homebrew.\n\n"
)
INSTRUCTIONS = (
    "You are editing a persistent Git worktree for a LocalCode session. "
    "Inspect the project, implement the requested changes on disk and run relevant commands and tests. "
    "Follow repository instructions. Leave edits uncommitted. Do not push or change git metadata. "
    "Network access is limited to local model services. Report what changed, exact checks run, "
    "failures and anything you could not verify. If the user only asks for information, do not edit.\n\n"
)


class WorkerError(Exception):
    pass


def event(turn, record, usage):
    """Only expose completed public text and tool results. Never forward raw events."""
    part = record.get("part") or {}
    kind = record.get("type")
    if kind == "error":
        raise WorkerError(str((record.get("error") or {}).get("message") or "OpenCode failed.")[:600])
    if kind == "step_finish":
        tokens = part.get("tokens") or {}
        usage["prompt_tokens"] += (tokens.get("input") or 0) + ((tokens.get("cache") or {}).get("read") or 0)
        usage["completion_tokens"] += (tokens.get("output") or 0) + (tokens.get("reasoning") or 0)
    if kind == "text" and part.get("text"):
        turn["answer"] = agent._THINK_RE.sub("", part["text"]).strip()[:24000]
    if kind != "tool_use":
        return
    state = part.get("state") or {}
    tool = part.get("tool", "tool")
    args = state.get("input") or {}
    meta = state.get("metadata") or {}
    status = state.get("status", "")
    command = tool in {"bash", "shell"}
    target = args.get("command") if command else args.get("path") or args.get("filePath")
    name = ("$ " if command else tool + " ") + str(target or "").removeprefix(turn["workdir"] + "/")
    code = (meta.get("metadata") or meta).get("exit")
    if isinstance(code, int):
        status = f"exit {code}"
    line = f"{name.strip()[:400]}  [{status}]"
    turn["status"] = line[:130]
    if command or state.get("status") == "error":
        line += "\n" + str(state.get("error") or state.get("output") or "")[-4000:].strip()
    turn["activity"] = (turn.get("activity", "") + line + "\n")[-20000:]


@contextlib.asynccontextmanager
async def process(command, cwd, env, *, merge_errors=True, umask=-1):
    proc = await asyncio.create_subprocess_exec(
        *command, cwd=cwd, env=env, umask=umask, start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT if merge_errors else asyncio.subprocess.DEVNULL,
        limit=8 * 1024 * 1024)
    try:
        yield proc
    finally:
        # Stop the private server, tools and outstanding children on stop, timeout or disconnect.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        await proc.communicate()


async def capture(command, cwd, env, limit=30000, timeout=60):
    async with asyncio.timeout(timeout):
        async with process(command, cwd, env) as proc:
            output = bytearray()
            while chunk := await proc.stdout.read(65536):
                output += chunk[:max(0, limit - len(output))]
            return await proc.wait(), output.decode(errors="replace")


class Workspace:
    def __init__(self, directory, repo, sid, start="HEAD"):
        self.start = start
        if not re.fullmatch("[a-f0-9]{32}", sid):
            raise WorkerError("Invalid workspace ID.")
        self.sid = sid
        self.repo = Path(repo) if repo is not None else None
        self.branch = "studio/" + sid[:12]
        self.base = directory / ("worktrees" if self.repo else "shells") / sid
        self.work = self.base / ("checkout" if self.repo else "work")
        self.home = self.base / "home"
        self.env = {
            "HOME": str(self.home), "PWD": str(self.work), "TMPDIR": str(self.home / "tmp") + "/",
            "PATH": f"{Path(sys.executable).resolve().parent}:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "SHELL": "/bin/bash", "USER": os.getenv("USER", "studio"), "LANG": "en_US.UTF-8",
            "OPENCODE_CONFIG": str(CONFIG), "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
            "HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ANALYTICS": "1",
            "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "PYTHONDONTWRITEBYTECODE": "1",
        }

    def sandbox(self, port=None):
        profile = PROFILE.read_text()
        if port is not None:
            profile += f'\n(allow network-outbound (remote ip "localhost:{int(port)}"))'
        args = [SANDBOX]
        for name, path in dict(WORK=self.work, DOTGIT=self.work / ".git", GIT=(self.repo or self.work) / ".git",
                               SCRATCH=self.home, CONFIG=CONFIG, RUNTIME=Path(sys.base_prefix).resolve()).items():
            args.extend(["-D", f"{name}={path}"])
        return [*args, "-p", profile]

    async def git(self, *args, limit=30000):
        env = dict(self.env, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
        return await capture([*self.sandbox(), *GIT, *args], self.work, env, limit)

    async def prepare(self):
        if not Path(SANDBOX).is_file():
            raise WorkerError("Command execution needs macOS sandbox-exec.")
        if self.repo and (self.repo.resolve() != self.repo or not (self.repo / ".git").is_dir()
                          or (self.repo / ".git").is_symlink()):
            raise WorkerError("The configured checkout is unavailable.")
        for path in (self.base, self.work, self.home, self.home / "tmp"):
            if path.resolve() != path:
                raise WorkerError("Workspace paths cannot be symlinks.")
        (self.home / "tmp").mkdir(mode=0o700, parents=True, exist_ok=True)
        if not self.repo:
            self.work.mkdir(mode=0o700, exist_ok=True)
            return
        if not self.work.exists():
            # Only the host creates worktrees. No repository hooks or user-provided Git arguments.
            cmd = [*GIT, "worktree", "add", "--no-track", "-b", self.branch, str(self.work), self.start]
            rc, out = await capture(cmd, self.repo, dict(
                self.env, PWD=str(self.repo), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1"))
            if rc:
                raise WorkerError("Could not create a worktree. Check HEAD and the branch on the Mac.\n" + out[:500])
        gitfile = self.work / ".git"
        if not gitfile.is_file() or gitfile.is_symlink():
            raise WorkerError("The session worktree is missing its Git link.")
        rc, info = await self.git("rev-parse", "--path-format=absolute", "--git-common-dir", "--abbrev-ref", "HEAD")
        if rc or info.splitlines() != [str(self.repo / ".git"), self.branch]:
            raise WorkerError("This worktree no longer matches the repository or branch. Start a new session.")

    async def changes(self):
        rc, status = await self.git("status", "--short", limit=6000)
        if rc:
            raise WorkerError("Git could not inspect the worktree.")
        rc, diff = await self.git("diff", "--no-ext-diff", "--no-textconv", "HEAD", "--")
        if rc:
            raise WorkerError("Git could not read the diff.")
        # git diff omits newly created files. Include small, regular additions without staging.
        rc, untracked = await self.git("ls-files", "--others", "--exclude-standard", "-z", limit=8000)
        for name in untracked.split("\0")[:-1][:12]:
            path = self.work / name
            if len(diff) >= 30000 or not path.resolve().is_relative_to(self.work) or not path.is_file():
                continue
            if path.stat().st_size <= 100000:
                _, patch = await self.git("diff", "--no-index", "--no-ext-diff", "--no-textconv",
                                          "--", "/dev/null", name)
                diff += patch
        return (status or "No changes.\n") + "\n" + diff[:30000] + ("\n… preview truncated" if len(diff) >= 30000 else "")

    async def run(self, model, turn, context=""):
        binary = shutil.which(agent.CFG.opencode_bin)
        if not binary:
            raise WorkerError("OpenCode v2 is missing. Run make opencode on the Mac.")
        turn.update(status="Preparing Mac shell", workdir=str(self.work))
        if self.repo:
            turn.update(status="Preparing worktree", branch=self.branch)
        await self.prepare()
        start = time.monotonic()
        usage = dict(prompt_tokens=0, completion_tokens=0)
        try:
            async with asyncio.timeout(1200):
                await self.invoke(binary, model, turn, usage, context)
        except TimeoutError:
            raise WorkerError("OpenCode timed out. Review the command log before continuing.") from None
        finally:
            turn["tokens"] = usage["completion_tokens"]
            agent._ledger("studio_agent" if self.repo else "studio_shell", model, usage, time.monotonic() - start)
            if self.repo:
                turn["changes"] = await self.changes()

    async def invoke(self, binary, model, turn, usage, context):
        # Keep the server's tool subprocesses restricted to model ports. Only the CLI
        # gets the additional outbound rule for this server's ephemeral loopback port.
        password = secrets.token_urlsafe(32)
        env = dict(self.env, OPENCODE_SERVER_PASSWORD=password, OPENCODE_PASSWORD=password)
        command = [*self.sandbox(), binary, "serve", "--hostname", "127.0.0.1", "--port", "0"]
        turn["status"] = "Starting OpenCode"
        async with process(command, self.work, env) as server:
            async with asyncio.timeout(20):
                while line := await server.stdout.readline():
                    match = re.search(rb"listening on http://127\.0\.0\.1:(\d+)", line)
                    if match:
                        port = int(match[1])
                        break
                else:
                    raise WorkerError("The private OpenCode server failed to start.")
            turn["status"] = "Working in " + turn["repo"] if self.repo else "Checking this Mac"
            instructions = INSTRUCTIONS if self.repo else SHELL_INSTRUCTIONS + context
            command = [*self.sandbox(port), binary, "run", "--server", f"http://127.0.0.1:{port}",
                       "--auto", "--format", "json", "--session", "ses_" + self.sid,
                       "--model", model, instructions + turn["prompt"]]
            async with process(command, self.work, env) as runner:
                async for raw in runner.stdout:
                    try:
                        record = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(record, dict):
                        event(turn, record, usage)
                if await runner.wait() or not turn["answer"]:
                    raise WorkerError("OpenCode closed without a final answer. Check the command log and changes.")

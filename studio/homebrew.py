"""Host-side Homebrew actions. Only user-submitted, validated operations run here."""
import asyncio
import json
import os
import pwd
import re
from pathlib import Path

from studio.workspace import capture, process, WorkerError

BREW = "/opt/homebrew/bin/brew"
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+_.@-]*", re.ASCII)
FLAGS = {
    "--version": set(), "update": set(), "doctor": set(),
    "list": {"--versions", "--formula", "--cask"},
    "info": {"--formula", "--cask"},
    "outdated": {"--verbose", "--formula", "--cask"},
    "upgrade": {"--dry-run", "--formula", "--cask"},
}
HELP = ("Use brew update, outdated, list, info, doctor, --version or upgrade. "
        "Use installed package names only, without paths or shell operators.")


def environment():
    user = pwd.getpwuid(os.getuid())
    return dict(HOME=user.pw_dir, USER=user.pw_name, LOGNAME=user.pw_name, LANG="en_US.UTF-8",
                PATH="/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin",
                HOMEBREW_NO_AUTO_UPDATE="1", HOMEBREW_NO_ANALYTICS="1", HOMEBREW_NO_ASK="1",
                HOMEBREW_NO_INSTALL_CLEANUP="1", GIT_TERMINAL_PROMPT="0", TERM="dumb")


def shell_request(prompt):
    """Route only explicit commands or the user's direct OpenCode update request."""
    if re.fullmatch(r"(?:please\s+)?(?:update|upgrade) opencode(?:-v2)?(?: on this mac)?"
                    r"(?: if (?:it['’]s|it is) not (?:the )?latest(?: version)?)?[.!]?", prompt, re.I):
        return "brew upgrade opencode-v2"
    if re.match(r"^brew\s", prompt):
        return prompt
    return None


def package_name(value):
    parts = value.split("/")
    return (len(parts) in (1, 3) and all(PACKAGE.fullmatch(p) and ".." not in p for p in parts))


def parse(prompt):
    words = prompt.split()
    if (len(words) < 2 or len(words) > 40 or words[0] != "brew" or words[1] not in FLAGS
            or any(c in prompt for c in "\r\n\0")):
        raise ValueError(HELP)
    verb = words[1]
    flags, names = [], []
    for arg in words[2:]:
        if arg in FLAGS[verb]:
            flags.append(arg)
        elif verb in ("list", "info", "outdated", "upgrade") and package_name(arg):
            names.append(arg)
        else:
            raise ValueError(HELP)
    if ("--formula" in flags and "--cask" in flags) or (verb == "info" and not names):
        raise ValueError(HELP)
    return [verb, *flags, *names]


async def installed():
    if not Path(BREW).is_file():
        raise WorkerError("Homebrew is missing from /opt/homebrew/bin.")
    # Homebrew can retain several kegs. Report the active version, not the last
    # directory in a lexical listing (10.50 can appear before 10.49).
    rc, output = await capture([BREW, "list", "--versions", "--json"], "/", environment(), limit=2000000)
    if not rc:
        try:
            data = json.loads(output)
            packages = {}
            for item in data["formulae"] + data["casks"]:
                name = item.get("name") or item["token"]
                if PACKAGE.fullmatch(name):
                    packages[name] = (item.get("linked_version") or item.get("optlinked_version")
                                      or " ".join(item["versions"]))
            return packages
        except (ValueError, TypeError, KeyError):
            pass
    # Older Homebrew versions have only text output.
    rc, output = await capture([BREW, "list", "--versions"], "/", environment(), limit=500000)
    if rc:
        raise WorkerError("Homebrew could not list installed packages.")
    packages = {}
    for line in output.splitlines():
        name, sep, versions = line.partition(" ")
        if sep and PACKAGE.fullmatch(name):
            packages[name] = versions.strip()
    return packages


def log(turn, text):
    text = re.sub(r"https?://[^\s/]+@", "https://", text)
    text = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
    turn["activity"] = (turn.get("activity", "") + text)[-50000:]


async def resolve(args, packages):
    """Expand a short name using the installed tap. Never accept an arbitrary tap from a client."""
    names = [arg for arg in args[1:] if not arg.startswith("-")]
    if not names:
        return args
    rc, output = await capture([BREW, "list", "--formula", "--full-name"], "/", environment(), limit=500000)
    if rc:
        raise WorkerError("Could not identify the installed formulae.")
    sources = {line.split("/")[-1]: line for line in output.splitlines() if package_name(line)}
    resolved = {}
    for name in names:
        short = name.split("/")[-1]
        full = sources.get(short, short)
        if short not in packages or name not in (short, full):
            raise WorkerError("Not installed by Homebrew: " + name)
        resolved[name] = full
    return [args[0], *(resolved.get(arg, arg) for arg in args[1:])]


async def execute(turn, args):
    # No shell, interactive stdin, inherited model tokens or user-controlled cwd.
    command = "brew " + " ".join(args)
    turn["status"] = command
    log(turn, "$ " + command + "\n")
    # The service runs with 077 for private sessions. Packages use Homebrew's
    # normal permissions without changing the parent process's umask.
    async with process([BREW, *args], "/", environment(), umask=0o022) as child:
        while chunk := await child.stdout.read(4096):
            log(turn, chunk.decode(errors="replace"))
        code = await child.wait()
    log(turn, f"\n[exit {code}]\n")
    if code:
        raise WorkerError(f"{command} exited with status {code}. See the Homebrew output.")


async def run(turn):
    args = turn["brew"]
    verb = args[0]
    try:
        async with asyncio.timeout(3600):
            before = await installed()
            args = await resolve(args, before)
            if verb in ("upgrade", "outdated"):
                await execute(turn, ["update"])
            await execute(turn, args)
            if verb == "upgrade" and "--dry-run" not in args:
                after = await installed()
                changed = [name for name in before if name in after and before[name] != after[name]]
                if changed:
                    turn["answer"] = "Updated packages\n\n" + "\n".join(
                        f"- {name}  {before[name]} → {after[name]}" for name in changed)
                else:
                    turn["answer"] = "Homebrew finished without changing any installed versions. Check the output for pinned or skipped packages."
                if "opencode-v2" in changed or any(a.split("/")[-1] == "opencode-v2" for a in args):
                    log(turn, f"Active OpenCode formula: {after.get('opencode-v2', 'unavailable')}\n")
            else:
                turn["answer"] = "Homebrew finished. See the command output above."
    except TimeoutError:
        raise WorkerError("Homebrew exceeded one hour. Check the installed versions before retrying.") from None

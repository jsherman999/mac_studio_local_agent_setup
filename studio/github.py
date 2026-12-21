"""GitHub access stays on the host. Never pass GitHub credentials to a checkout or model."""
import asyncio
import json
import os
import re
import tempfile
import time
from pathlib import Path

from studio.workspace import GIT, Workspace, WorkerError, capture, process


class GitError(WorkerError):
    pass


def origin_name(url):
    """Only accept an unambiguous GitHub URL. Never send credentials to a supplied remote."""
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                         r"([A-Za-z0-9-]+/[\w.-]+?)(?:\.git)?/?", url, re.ASCII)
    return match[1] if match else ""


class GitHub:
    def __init__(self, state):
        self.root = state / "github"
        self.user = os.getenv("STUDIO_GITHUB_USER", "").strip()
        self.items = {}
        self.expires = 0
        self.lock = asyncio.Lock()
        self.fetch_lock = asyncio.Lock()
        self.synced = {}
        # Explicit environment and trusted cwd. Ignore inherited tokens, Git rewrites,
        # proxy settings, askpass commands, repository config and credential helpers.
        self.env = dict(HOME=str(Path.home()), PATH="/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
                        GH_PROMPT_DISABLED="1", GH_HOST="github.com", GH_NO_UPDATE_NOTIFIER="1",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                        GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https", LC_ALL="C")
        self.git = [*GIT, "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
                    "-c", "http.followRedirects=false", "-c", "fetch.recurseSubmodules=false",
                    "-c", "push.recurseSubmodules=no", "-c", "push.followTags=false"]

    async def command(self, cmd, cwd, error, env=None, limit=8_000_000):
        try:
            rc, output = await capture(cmd, cwd, env or self.env, limit, timeout=300)
        except (OSError, TimeoutError):
            raise GitError(error) from None
        if rc or len(output.encode()) >= limit:
            raise GitError(error)
        return output

    async def catalog(self, refresh=False):
        if not self.user:
            raise GitError("GitHub integration is disabled on this Mac.")
        async with self.lock:
            if not refresh and time.monotonic() < self.expires:
                return self.items
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            error = "GitHub unavailable. Check the Mac’s connection and gh auth status."
            login = await self.command(["gh", "api", "user", "--jq", ".login"], self.root, error)
            if self.user.lower() != login.strip().lower():
                raise GitError("GitHub CLI account differs from STUDIO_GITHUB_USER.")
            raw = await self.command([
                "gh", "api", "--paginate", "user/repos?affiliation=owner&per_page=100&sort=updated",
                "--jq", ".[] | {id, full_name, default_branch, private, archived, push:.permissions.push} | @json"
            ], self.root, error)
            items = {}
            for line in raw.splitlines():
                item = json.loads(line)
                name = item["full_name"]
                if (name.split("/")[0].lower() == self.user.lower() and
                        re.fullmatch(r"[A-Za-z0-9-]+/[\w.-]+", name, re.ASCII)):
                    items[name] = item
            self.items = items
            self.expires = time.monotonic() + 300
            return items

    async def lookup(self, name):
        item = (await self.catalog()).get(name)
        if not item:
            raise GitError("Repository unavailable for this GitHub account. Refresh the list.")
        return item

    async def checkout(self, name, refresh=False):
        item = await self.lookup(name)
        repo = self.root / str(int(item["id"]))
        async with self.fetch_lock:
            if refresh or time.monotonic() >= self.synced.get(repo, 0):
                repo.mkdir(mode=0o700, exist_ok=True)
                if not (repo / ".git").is_dir():
                    await self.command([*self.git, "init", "-q"], repo, "Could not initialize the GitHub cache.")
                # All branches, full history, no executable worktree, hooks or saved credential URL.
                await self.command([*self.git, "fetch", "--quiet", "--prune", "--tags", "--no-recurse-submodules",
                                    f"https://github.com/{name}.git", "+refs/heads/*:refs/remotes/origin/*"],
                                   repo, "Could not fetch this repository. Check GitHub access and disk space.")
                self.synced[repo] = time.monotonic() + 120
        return repo

    async def source(self, name, branch, refresh=False):
        repo = await self.checkout(name, refresh)
        refs = await self.branches(repo)
        if branch not in refs:
            raise GitError("Choose an existing branch in GitHub. Empty repositories have no branch to edit.")
        return repo, "refs/remotes/origin/" + branch

    async def branches(self, repo):
        return (await self.command([*GIT, "for-each-ref", "--format=%(refname:strip=3)", "refs/remotes/origin/"],
                                   repo, "Git could not list branches.")).splitlines()

    async def browse(self, name, branch="", path="", refresh=False):
        item = await self.lookup(name)
        repo = await self.checkout(name, refresh)
        error = "Git could not read this branch or file."
        branches = await self.branches(repo)
        if not branches:
            return {"branches": [], "entries": []}
        branch = branch or item["default_branch"]
        if branch not in branches or "\0" in path or (path and any(p in ("", ".", "..") for p in path.split("/"))):
            raise GitError("Choose a valid branch and repository path.")
        key = "refs/remotes/origin/" + branch + ":" + path
        kind = await self.command([*GIT, "cat-file", "-t", key], repo, error)
        result = dict(branch=branch, branches=branches, path=path)
        if kind.strip() == "tree":
            files = await self.command([*GIT, "ls-tree", "-z", key], repo, error)
            entries = []
            for line in files.split("\0")[:-1]:
                meta, filename = line.split("\t", 1)
                entries.append(dict(name=filename, kind=meta.split()[1]))
            result["entries"] = sorted(entries, key=lambda f: (f["kind"] != "tree", f["name"].lower()))
        elif kind.strip() == "blob":
            # A symlink is a blob containing its target name. Never open a filesystem path.
            result["size"] = int(await self.command([*GIT, "cat-file", "-s", key], repo, error))
            if result["size"] <= 512000:
                data = await self.command([*GIT, "cat-file", "blob", key], repo, error)
                if "\0" not in data and "\ufffd" not in data:
                    result["text"] = data
        else:
            raise GitError("Open submodules in their own repository.")
        return result

    async def download(self, name, branch, path, response, request):
        file = await self.browse(name, branch, path)
        if "size" not in file:
            raise GitError("Select a file to download.")
        key = "refs/remotes/origin/" + file["branch"] + ":" + path
        repo = await self.checkout(name)
        async with process([*GIT, "cat-file", "blob", key], repo, self.env, merge_errors=False) as proc:
            await response.prepare(request)
            while data := await proc.stdout.read(65536):
                await response.write(data)
            await response.write_eof()
        return response

    async def destination(self, workspace, name):
        if "/" in name:
            return name
        rc, url = await workspace.git("remote", "get-url", "--push", "--all", "origin")
        if rc:
            return ""
        full = origin_name(url.strip())
        return full if full.split("/")[0].lower() == self.user.lower() else ""

    async def push_branches(self, name):
        """List live branch names without fetching objects into the original checkout."""
        await self.lookup(name)
        refs = await self.command([*self.git, "ls-remote", "--branches", f"https://github.com/{name}.git"],
                                  self.root, "Could not read remote branches.")
        return [line.split("\trefs/heads/", 1)[1] for line in refs.splitlines() if "\trefs/heads/" in line]

    async def validate_branch(self, branch):
        error = "Choose a valid Git branch name, such as main or feature/changes."
        if (not branch or len(branch.encode()) > 255 or branch.startswith(("-", "+", "refs/"))
                or branch == "HEAD" or "\0" in branch):
            raise GitError(error)
        await self.command([*GIT, "check-ref-format", "refs/heads/" + branch], self.root.parent, error)

    async def push(self, workspace, name, head, branch):
        await self.validate_branch(branch)
        # Recheck the logged-in account and repository permissions before each push.
        item = (await self.catalog(refresh=True)).get(name)
        if not item or not item["push"] or item["archived"]:
            raise GitError("This branch is unavailable for publishing.")
        # Use the verified repository and an explicit, non-forced destination ref. Network Git
        # runs in a clean temporary repository, never in the agent's checkout.
        error = (f"Push to {branch} failed. Check branch protection, access or newer commits on GitHub. "
                 "The local commit is safe. Retry or choose another branch.")
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            await self.command([*self.git, "init", "--bare", "-q"], tmp, error)
            env = dict(self.env, GIT_ALTERNATE_OBJECT_DIRECTORIES=str(workspace.repo / ".git/objects"))
            await self.command([*self.git, "push", "--porcelain", "--no-verify", f"https://github.com/{name}.git",
                                f"{head}:refs/heads/{branch}"], tmp, error, env)
        self.synced.clear()


class Publication:
    """Review a snapshot and publish only the exact reviewed tree and session ref."""
    def __init__(self, github, workspace: Workspace, name):
        self.github, self.workspace, self.name = github, workspace, name

    async def run(self, data):
        job = self.workspace
        action = data.get("action", "review")
        if not self.github.user or not job.work.is_dir() or action not in ("review", "commit", "publish", "push"):
            raise GitError("Choose an existing coding session and a Git action.")
        await job.prepare()
        target = await self.github.destination(job, self.name)
        if action in ("publish", "push") and (not target or data.get("target") != target):
            raise GitError("This session has no matching GitHub destination. Reload the review.")
        push_branch = data.get("push_branch", "main")
        if action != "review" and target:
            await self.github.validate_branch(push_branch)
        message = data.get("message", "").strip()
        if action in ("commit", "publish") and (not message or len(message) > 4096 or "\0" in message):
            raise GitError("Enter a commit message of up to 4,096 characters.")

        # The model never gets this process or its permissions. Use a disposable index,
        # no project hooks, no global filters and no credential environment.
        with tempfile.TemporaryDirectory(dir=job.base) as tmp:
            env = dict(job.env, HOME=tmp, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                       GIT_INDEX_FILE=tmp + "/index", GIT_ALLOW_PROTOCOL="",
                       GIT_AUTHOR_NAME=self.github.user, GIT_COMMITTER_NAME=self.github.user,
                       GIT_AUTHOR_EMAIL=f"{self.github.user}@users.noreply.github.com",
                       GIT_COMMITTER_EMAIL=f"{self.github.user}@users.noreply.github.com")

            async def git(*args):
                return (await self.github.command([*GIT, *args], job.work,
                                                  "Git could not prepare the changes. Check the worktree on the Mac.",
                                                  env)).rstrip("\n")

            head = await git("rev-parse", "HEAD")
            await git("read-tree", head)
            await git("add", "--all", "--", ".")
            tree = await git("write-tree")
            changed = tree != await git("rev-parse", head + "^{tree}")
            version = head + "." + tree
            if action == "review":
                stat = await git("diff", "--no-ext-diff", "--no-textconv", "--stat", head, tree)
                rc, diff = await capture([*GIT, "diff", "--no-ext-diff", "--no-textconv", head, tree],
                                         job.work, env, 120000)
                if rc:
                    raise GitError("Could not preview this commit.")
                choices = []
                warning = ""
                if target:
                    try:
                        async with asyncio.timeout(12):
                            choices = await self.github.push_branches(target)
                    except (GitError, TimeoutError):
                        warning = "Could not load remote branches. Check the destination before pushing."
                return dict(target=target, branch=job.branch, version=version, head=head,
                            push_branch="main", branches=choices, warning=warning,
                            changed=changed, stat=stat[:16000], diff=diff,
                            truncated=len(diff.encode()) >= 120000 or len(stat) > 16000)
            if data.get("version") != version:
                raise GitError("The session changed. Review the current files before publishing.")
            if action in ("commit", "publish"):
                if not changed:
                    raise GitError("There are no changes to commit.")
                commit = await git("commit-tree", tree, "-p", head, "-m", message)
                await git("update-ref", "-m", "LocalCode commit", "refs/heads/" + job.branch, commit, head)
                head = commit
                del env["GIT_INDEX_FILE"]
                await git("read-tree", head)
            elif changed:
                raise GitError("Commit the pending changes before pushing.")
            result = dict(head=head, branch=job.branch, target=target, push_branch=push_branch, pushed=False, error="")
            if action in ("publish", "push"):
                try:
                    await self.github.push(job, target, head, push_branch)
                    result["pushed"] = True
                except GitError as exc:
                    result["error"] = str(exc)
            return result

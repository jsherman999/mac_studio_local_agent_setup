# LocalCode on a trusted LAN

LocalCode is a shared chat and coding app for the local model stack. Open the same session
on a phone and computer without signing in. It has its own history and
doesn't import Claude, Codex, OpenCode or Night Elves conversations.

**Upgrading from Studio?** LocalCode is the new app name. The Mac Studio is
the host. The URL, saved sessions, worktrees and launchd service stay the
same. Existing `STUDIO_*` settings and `studio/` paths still work.

![A local answer and its Python code open side by side](studio-code.png)

## Start the app

Install [the Mac Studio model services](../README.md#install-the-studio) first.
The web app uses `uv` and bundled HTML, JavaScript, CSS and SVG. No frontend
build, account or hosted chat key is required. Run commands from the checkout.

| Command | Result |
|---|---|
| `make web` | Foreground on [127.0.0.1:8780](http://127.0.0.1:8780) |
| `make web-lan` | Foreground on loopback and one private LAN address |
| `make web-boot` | Install and start the LAN LaunchDaemon now and at every boot, running as your user |
| `make web-install` | Start the LAN LaunchAgent now and at user login |
| `make test` | Run the offline suite, including mock model, Jev, SearXNG and HTTP tests |

Choose one server command. Stop a foreground server with Control-C first.
Run `make web-boot` as the Mac user who owns the checkout. The installer
primes the offline Python environment, uses sudo to install the system
plist and moves an existing LocalCode login plist into the log directory.
Keep the checkout and the user's home in place. Re-run the installer if
you move the checkout or change the app's Python dependencies.

The boot service runs under your account and launchd restarts it if it exits.
It retries while waiting for a private LAN address. The local models and
search still start at user login. If a service comes up later, reload LocalCode
to refresh the model list. To check the boot service and find its addresses, run

```bash
launchctl print system/com.local-agent.studio | head
lsof -nP -iTCP:8780 -sTCP:LISTEN
tail -n 10 ~/Library/Logs/local-agent-mcp/studio.log
```

On the same Wi-Fi or Ethernet subnet, open `http://<Mac LAN IPv4>:8780` in
Safari or another browser. Use the numeric address shown by the server.
The chat window opens directly. The gear menu switches between light and
dark themes. Use the LAN listener only on a network you trust. Anyone on
that subnet can read, rename or delete any session and use the enabled tools.

**Upgrading from a version that required a key?** Restart the service after
updating the checkout, then reload open browser tabs. LocalCode ignores the
old key file and clears the saved key in the browser. Existing chats stay
in place. The LocalCode API also accepts requests without an access key.

## Use a session

- Choose the model below the prompt. Press Enter on desktop to send and
  Shift-Enter for a newline. On a phone use the arrow to send. The plus
  button inserts a UTF-8 text file from your device into the draft.
- Start another chat with **New session** or Command-Shift-O. Open the sidebar
  on small screens using the top-left button. Search by title, resume a session
  and use the menu beside its title to rename or delete it.
- LocalCode runs one turn at a time across sessions. Leave the tab or reload
  to reconnect to a running turn. **Stop** cancels a model request. Some
  engines may finish their current generation after disconnection. Homebrew
  jobs continue in the background.
- Recent complete prompt and answer pairs follow a model switch, within the
  configured character budget. Previous web excerpts stay in Sources. The
  tools get just the new task. Incomplete turns are omitted from model history.
- **Browser** opens a sandboxed preview on the device. Use the address bar
  or click a link in an answer. Some sites block embedding or require features
  the sandbox disables. The external-link button opens a normal tab. Back and
  reload use URLs entered in LocalCode. The app can't read cross-origin navigation
  inside the frame. Previewing a page doesn't give its text to the model.
- **Sources** shows search snippets and Jev page text. Click a title to preview
  its page or the domain to open a new tab. **Code** collects code blocks
  and worktree reports for inspection and copying.

## Models and tools

LocalCode reads `~/.config/local-agent/local-agent.env` using the MCP server's
loader. Environment variables override that file. Restart the server after
changing settings. Model, search and Jev endpoints must use loopback HTTP.
Browser clients cannot supply backend addresses, model endpoints or shell commands
to a general-purpose tool API.

### Local models

The picker uses the configured general, coder and fast role IDs. The Mac Studio
profile also includes Qwen4 from [the OpenCode configuration](../config/opencode.json).
The mini profile uses its configured LM Studio roles. LocalCode uses the selected
model for an entire answer and reports errors if the service is unavailable.
Nano and Qwen stream text. Inkling returns its answer in one chunk.

On the Mac Studio profile, `STUDIO_DISCOVER=1` also checks LM Studio's
`/api/v1/models` on port 1234 for language models and recognizes the optional
Relic Y2K 20B service on port 1999 by its health response on page load. Relic
uses its own streaming chat format. Set `STUDIO_DISCOVER=0` to skip both
probes. Loading additional models may cause memory pressure. Discovery
doesn't install models or test generation. The server records model, token
counts when provided and elapsed time in the existing usage ledger.

### Search and Jev

**Web** runs one SearXNG query using the current prompt. Keep it short and
omit secrets. The query can reach upstream search engines. LocalCode passes
up to six numbered snippets to the selected local model. Check the sources
before relying on the answer. Use `make search` to install SearXNG.

**Use Jev** opens a separate task form. Enter the starting URL and goal, then
choose **Run Jev**. This requires a separately installed
[Jev service](https://github.com/jsherman999/jev_local_web_seatch-). LocalCode
requests an isolated browser with up to 12 decisions and a 120-second execution
budget. It polls the job and passes the final page text to the local model.
The preview and Jev use independent browser sessions.

Jev can click controls and submit forms. It sends observations and goals to
hosted providers and can spend credits. Use only trusted sites and authorized
actions. A public starting URL check cannot restrict later browser navigation.
Stop requests cancellation when a job ID is known. Actions already taken
may persist. Check Jev before retrying after a network failure. LocalCode
never automatically resubmits the job.

```bash
curl -fsS http://127.0.0.1:8776/ready
./scripts/check-search.sh http://127.0.0.1:8888
```

The default `STUDIO_JEV_URL` is `http://127.0.0.1:8776`. Set
`STUDIO_JEV_URL=` to hide Jev. If the service requires authentication, set
`JEV_API_TOKEN` privately on the Mac. Never include it in a prompt or URL.

### Mac shell

Plain chat answers from the model. **Shell** lets the model run commands on
the Mac without choosing a repository. To enable it, install OpenCode v2 with
`make opencode`, set `STUDIO_SHELL=1` in `~/.config/local-agent/local-agent.env`
and [restart LocalCode](#access-and-maintenance). Reload open tabs. This setting
is independent of `STUDIO_REPOS` and `STUDIO_GITHUB_USER`.

1. Tap **Shell** beside the model picker or choose **Mac shell** from the
   tools menu. To retry an earlier chat question, tap **Use Mac shell** under
   its answer. An existing draft is preserved.
2. Select an OpenCode model, enter your request and tap **Run on Mac**.
   Try “Run sw_vers and uname -m” or “Is OpenCode on this Mac up to date?”
   Mistral 5 Nano, Qwen4 35B A3B and Inkling 2 Mini support the shell.
3. Check **Commands and tool activity** for commands, output and exit codes.
   Follow-ups reuse the session's shell files and OpenCode conversation.
   Tap **Shell** again or close the mode bar to return to plain chat.

![Qwen running uname and sw_vers from the Mac shell on a phone](studio-shell.png)

**Anyone on the served subnet can use enabled shell access.** Commands run in
a macOS sandbox. They can inspect system information, installed programs,
Homebrew packages and accessible processes. The shell uses a separate home
and a writable folder at `~/.local/share/local-agent/studio/shells/<session ID>/work`.
Personal files, admin commands and arbitrary network connections are restricted.
Some tools, including privileged macOS executables such as `ps`, may fail.
Use **Code in repo** to edit project files and run tests in a Git worktree.

For OpenCode version questions, LocalCode requests the
[latest stable release](https://github.com/anomalyco/opencode/releases/latest)
from GitHub's public API and gives the release tag to the model. This request
sends no prompt or GitHub credential. A version check does not install software.
Deleting the chat leaves the shell folder on the Mac.

### Homebrew

**Every device on the served subnet can list installed packages and upgrade
software on the Mac when this tool is enabled.** Enable it only where you
trust every client. Set `STUDIO_BREW=1` in `~/.config/local-agent/local-agent.env`,
[restart LocalCode](#access-and-maintenance) and reload the page. Set it to
`0` to disable the tool. This setting works independently of `STUDIO_SHELL`.

1. Tap **Homebrew** under the prompt in a new session or open **More tools**
   (the sliders beside the prompt) and choose **Homebrew**.
2. Choose an action or an installed package. The prompt shows the command
   before you run it. To preview one upgrade, enter
   `brew upgrade --dry-run opencode-v2`.
3. Tap **Run brew**. Expand **Homebrew output** to see each command and its
   exit status. You can leave the page and reopen the session during a job.

![LocalCode on a phone with Upgrade OpenCode selected](localcode-homebrew.png)

| Action | Command | Effect |
|---|---|---|
| Refresh Homebrew | `brew update` | Update Homebrew and its package information |
| Check for updates | `brew outdated --verbose` | Show available package upgrades |
| List installed versions | `brew list --versions` | Show installed versions, including retained ones |
| Upgrade OpenCode | `brew upgrade opencode-v2` | Upgrade OpenCode and required dependencies |
| Preview all upgrades | `brew upgrade --dry-run` | Show what Homebrew would upgrade |
| Upgrade all packages | `brew upgrade` | Upgrade all eligible packages |

LocalCode runs `brew update` before checking for outdated packages or
upgrading, including previews. A short formula name uses the installed tap
when more than one tap supplies it. The picker shows the active version
when Homebrew reports one. Old versions can remain on disk until cleanup.

You can also enter `brew --version`, `brew doctor`, `brew list` or
`brew info <installed-package>`. **Shell** recognizes direct supported
`brew` commands and requests such as “Update OpenCode on this Mac”. Plain
chat does not run them. LocalCode passes validated arguments directly to
`/opt/homebrew/bin/brew` as the service user. The tool does not accept
shell operators, arbitrary installs, removals or `sudo`. Packages requiring
interactive approval or admin privileges may need attention on the Mac.

LocalCode's Python server runs Homebrew separately from the model. The
model's sandbox cannot write Homebrew lock files. A package job waits for
the current turn to finish and shares the same queue as coding and shell
tasks. Only one Homebrew job can be pending or running. Jobs time out after
one hour. The next LocalCode task starts a fresh OpenCode process using the
updated executable. Restart any independently running OpenCode servers when
you want them to use the new version.

### Code in repo

**Anyone on the selected subnet can ask the agent to read project files,
edit worktrees and run commands.** Only enable this on a trusted LAN with
trusted repositories. Files, Git history and tool output can contain secrets.
Keep both `STUDIO_REPOS` and `STUDIO_GITHUB_USER` empty for chat without repository access.

1. On the Mac, install OpenCode v2 with `make opencode`. LocalCode uses
   [the bundled providers and rules](../config/opencode.json) and requires
   macOS `sandbox-exec`.
2. Edit `~/.config/local-agent/local-agent.env` to list the checkouts you
   want to offer. Use distinct folder names inside `LOCAL_AGENT_ALLOWED_ROOTS`.
   Each checkout needs a real `.git` directory and at least one commit.
   Replace these example paths with local repositories.

   ```ini
   STUDIO_REPOS=~/src/one:~/src/two
   ```

3. [Restart LocalCode](#access-and-maintenance) and reload the page. Choose
   **Code in repo** on a new session or from the tools menu under the prompt.
   Select a repository and a model. The default Mac Studio profile offers Mistral
   5 Nano, Qwen4 35B A3B and Inkling 2 Mini for coding.
4. Describe the change and how to test it. For example, try “Fix the addition
   bug in mathlib.py, run python3 check.py and report the result.” Choose
   **Run agent**. Expand **Commands and tool activity** to check the commands,
   exit codes when available and recent output. **Stop** can leave partial edits.
5. Select **Changes** to see a snapshot of Git status and the cumulative diff
   at the end of the turn. **Copy path** gives the checkout location on the Mac.

![LocalCode showing a real test run and the resulting Git diff](studio-agent.png)

#### Where edits go

The first coding task creates a Git worktree on a new branch named
`studio/<first 12 characters of session ID>`. The starting point is the local
checkout's `HEAD` or the selected GitHub branch for a remote repository.
Uncommitted changes, ignored files and installed dependencies in the original
checkout are absent. LocalCode stores the worktree at
`~/.local/share/local-agent/studio/worktrees/<session ID>/checkout`.

Continue the same conversation to keep the edits and OpenCode history.
Use **New session** for a fresh worktree or another repository. Returning
to chat leaves the worktree in place. Edits stay uncommitted until you
[choose a Git action](#github) or commit them from the Mac.
Use the path copied from **Changes** in Terminal to inspect the complete result.

```bash
cd "/path/copied/from/Changes"
git status --short
git diff HEAD
```

Review new files separately since Git omits untracked files from the diff.
Commit the changes you want in this checkout, then merge or cherry-pick the
commit into your target branch as usual. Deleting a session keeps the
worktree, its branch, OpenCode state and any Jev jobs. To retire a finished
worktree, save your work and run `git worktree list` in the original repo,
then `git worktree remove "/path/copied/from/Changes"` for that clean checkout.
Only remove a worktree once you no longer need to continue its session.

#### Execution limits

- LocalCode launches a private OpenCode server for each run, with a per-session
  home and a [macOS sandbox profile](../studio/worker.sb). Commands run
  automatically within those limits. They can write the checkout and the
  session's scratch files. Git metadata is read-only to the worker.
- Worker network connections are limited to local model ports. Tests that
  download dependencies or need other services can fail. Review the command
  output before relying on the answer. Each OpenCode run has a 20-minute limit.
- The activity log keeps the last 20,000 characters, with up to 4,000 from
  each command's output. Diff previews show up to 30,000 characters and
  include up to 12 small new files. Check the checkout for the full changes.
- The sandbox reduces access to other files and services. It cannot make
  arbitrary code safe. Use a separate machine or VM for untrusted clients
  or projects.

### GitHub

**This feature shares the Mac's GitHub access on the selected subnet.**
Any device there can read private code, run coding tasks and publish branches
under your account. A push can trigger repository workflows. Only enable
GitHub on a network where you trust every client. Use `make web` on loopback
if you want the feature only on this Mac.

#### Connect the Mac once

1. Install GitHub CLI with `brew install gh` if needed. As the user running
   LocalCode, check `gh auth status --hostname github.com`. If signed out, run
   `gh auth login --hostname github.com --git-protocol https --web`. Choose
   an account with the desired repository read and write permissions.
2. Run `gh api user --jq .login`. Put that username in
   `~/.config/local-agent/local-agent.env`, for example
   `STUDIO_GITHUB_USER=your-github-login`. Leave the setting empty to
   disable GitHub. No token, password or browser key belongs in this file.
3. [Restart LocalCode](#access-and-maintenance) and reload the page. The
   **GitHub** panel shows the connected account and repository count.

LocalCode uses the service user's saved GitHub CLI login across restarts. The
web app passes no GitHub token to the model, browser or worktree. If the CLI
uses a locked login keychain, GitHub may become available only after login.
If credentials expire, are revoked or the account changes, check
`gh auth status` on the Mac and sign in again. LocalCode checks the configured
login before listing repositories and before every push.

#### Browse files and start a session

Open **GitHub** in the top bar or beside the repository picker. Search the
account's owned repositories, including private ones. The list includes all
pages and refreshes after five minutes or with **Refresh repositories**.
Choose a repository, then a branch. Open folders to read text files. Large
or binary files have a download link. Symlinks show the stored link text.
Submodules and Git LFS payloads require separate access. Empty repositories
need a first commit before they can be used for coding.

Choose **Code in repo** to work from that branch. If the current session
already has a worktree, **New session** starts a separate one. LocalCode fetches
full Git history and branches on demand under
`~/.local/share/local-agent/studio/github/<repository ID>`. It refreshes the
selected branch before creating a new worktree. Follow-ups stay in the same
worktree. The file browser shows the fetched branch, with **Refresh files**
for a fresh fetch. Use **Changes** to see uncommitted work.

#### Commit and push

1. After a coding turn finishes, select **Commit** under the reply or
   **Changes** then **Review & commit**. LocalCode reads the current worktree.
   The review includes tracked edits, deletions and new files that Git does
   not ignore. Inspect the file list and diff for secrets or unrelated changes.
2. Check **Push to**. It defaults to `main` even when the worktree started
   on another branch. Choose an existing GitHub branch, the session branch
   or **New branch…** to enter another name. If the destination does not
   exist, a successful push creates it. Review any earlier commits in the
   branch before publishing. Git pushes the commit and its reachable history.
3. Enter a message. **Commit** saves locally on the worktree's `studio/…`
   branch. **Commit & push** also publishes directly to the chosen branch
   on GitHub. Your original local checkout stays in place. A local checkout
   needs one GitHub `origin` push URL belonging to the configured account.
4. To publish a saved commit or retry a failed push, reopen **Commit**, check
   the destination and use **Push to GitHub**. **Open commit on GitHub** shows
   a successful push. Reload the review if files change after you open it.

![LocalCode commit review with a sample change to a Python file](studio-commit.png)

Only the host performs these Git operations. LocalCode verifies the session
branch, disables repository hooks for these operations and uses a temporary
index. **Direct pushes to main are enabled for everyone on the served subnet
when GitHub access is enabled.** LocalCode validates the branch name, uses the
verified HTTPS repository URL and never force-pushes. A protected branch or
divergent remote history can block a push. The local commit stays in the
worktree. Select a new branch to publish it separately. GitHub workflow
permissions and file limits still apply.

Disabling GitHub stops new requests. Cached repositories, worktrees and
prior transcripts stay on disk. Protect backups and keep any caches needed by
existing worktrees. The [GitHub CLI sign-in guide](https://cli.github.com/manual/gh_auth_login)
describes how the CLI stores the login on the host.

## Access and maintenance

- The LAN listener uses the first private IPv4 subnet on a macOS `en` interface.
  It checks the client address, Host and Origin when present. The UI and API
  do not require authentication. HTTP is unencrypted. Avoid
  public Wi-Fi, port forwarding and public tunnels.
- The Mac stores plaintext chats in
  `~/.local/share/local-agent/studio/sessions.sqlite3`. The database contains
  prompts, responses, source excerpts, command logs and diff previews. Protect
  backups. For access only on the Mac, stop the LAN service and use `make web`.
- If the address changes, restart the service. If a phone cannot connect,
  check the subnet, Wi-Fi client isolation and the Mac firewall. The page
  should open directly and `curl -fsS http://127.0.0.1:8780/api/config`
  should return the model list without credentials.

Restart the installed service while idle after config or address changes.
Use the command matching the installation method.

```bash
# Boot service (make web-boot)
sudo launchctl kickstart -k system/com.local-agent.studio

# Login service (make web-install)
launchctl print "gui/$(id -u)/com.local-agent.studio" | head
launchctl kickstart -k "gui/$(id -u)/com.local-agent.studio"
```

To uninstall automatic startup, use only the pair for the installed service.
These commands preserve chats and worktrees.

```bash
# Boot service
sudo launchctl bootout system/com.local-agent.studio
sudo mv /Library/LaunchDaemons/com.local-agent.studio.plist /Library/com.local-agent.studio.plist.disabled

# Login service
launchctl bootout "gui/$(id -u)/com.local-agent.studio"
mv ~/Library/LaunchAgents/com.local-agent.studio.plist ~/.local/share/local-agent/studio/
```

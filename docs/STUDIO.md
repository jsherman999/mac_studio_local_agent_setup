# Studio on a trusted LAN

Studio is a shared chat app for the local model stack. Open the same session
on a phone and computer without signing in. It has its own history and
doesn't import Claude, Codex, OpenCode or Night Elves conversations.

![A local answer and its Python code open side by side](studio-code.png)

## Start the app

Install [the Studio model services](../README.md#install-the-studio) first.
The web app uses `uv` and bundled HTML, JavaScript, CSS and SVG. No frontend
build, account or hosted chat key is required. Run commands from the checkout.

| Command | Result |
|---|---|
| `make web` | Foreground on [127.0.0.1:8780](http://127.0.0.1:8780) |
| `make web-lan` | Foreground on loopback and one private LAN address |
| `make web-install` | Start the LAN LaunchAgent now and at user login |
| `make test` | Run the offline suite, including mock model, Jev, SearXNG and HTTP tests |

Choose one server command. Stop a foreground server with Control-C before
installing the LaunchAgent. The login service needs the checkout to stay in
place. To find its URLs and check its state, run

```bash
launchctl print "gui/$(id -u)/com.local-agent.studio" | head
lsof -nP -iTCP:8780 -sTCP:LISTEN
tail -n 10 ~/Library/Logs/local-agent-mcp/studio.log
```

On the same Wi-Fi or Ethernet subnet, open `http://<Mac LAN IPv4>:8780` in
Safari or another browser. Use the numeric address shown by the server.
The chat window opens directly. The gear menu switches between light and
dark themes. Use the LAN listener only on a network you trust. Anyone on
that subnet can read, rename or delete any session and use the enabled tools.

**Upgrading from a version that required a key?** Restart the service after
updating the checkout, then reload open browser tabs. Studio ignores the
old key file and clears the saved key in the browser. Existing chats stay
in place. The Studio API also accepts requests without an access key.

## Use a session

- Choose the model below the prompt. Press Enter on desktop to send and
  Shift-Enter for a newline. On a phone use the arrow to send. The plus
  button inserts a UTF-8 text file from your device into the draft.
- Start another chat with **New session** or Command-Shift-O. Open the sidebar
  on small screens using the top-left button. Search by title, resume a session
  and use the menu beside its title to rename or delete it.
- The Studio runs one turn at a time across sessions. Leave the tab or reload
  to reconnect to a running turn. **Stop** cancels the request. Some engines
  may finish their current generation after disconnection.
- Recent complete prompt and answer pairs follow a model switch, within the
  configured character budget. Previous web excerpts stay in Sources. The
  tools get just the new task. Incomplete turns are omitted from model history.
- **Browser** opens a sandboxed preview on the device. Use the address bar
  or click a link in an answer. Some sites block embedding or require features
  the sandbox disables. The external-link button opens a normal tab. Back and
  reload use URLs entered in Studio. The app can't read cross-origin navigation
  inside the frame. Previewing a page doesn't give its text to the model.
- **Sources** shows search snippets and Jev page text. Click a title to preview
  its page or the domain to open a new tab. **Code** collects code blocks
  and worktree reports for inspection and copying.

## Models and tools

Studio reads `~/.config/local-agent/local-agent.env` using the MCP server's
loader. Environment variables override that file. Restart the server after
changing settings. Model, search and Jev endpoints must use loopback HTTP.
Browser clients cannot supply backend addresses, model endpoints or shell commands
to a general-purpose tool API.

### Local models

The picker uses the configured general, coder and fast role IDs. The Studio
profile also includes Qwen4 from [the OpenCode configuration](../config/opencode.json).
The mini profile uses its configured LM Studio roles. Studio uses the selected
model for an entire answer and reports errors if the service is unavailable.
Nano and Qwen stream text. Inkling returns its answer in one chunk.

On the Studio profile, `STUDIO_DISCOVER=1` also checks LM Studio's
`/api/v1/models` on port 1234 for language models and recognizes the optional
Relic Y2K 20B service on port 1999 by its health response at startup. Relic
uses its own streaming chat format. Set `STUDIO_DISCOVER=0` to skip both
probes. Loading additional models may cause memory pressure. Discovery
doesn't install models or test generation. The server records model, token
counts when provided and elapsed time in the existing usage ledger.

### Search and Jev

**Web** runs one SearXNG query using the current prompt. Keep it short and
omit secrets. The query can reach upstream search engines. Studio passes
up to six numbered snippets to the selected local model. Check the sources
before relying on the answer. Use `make search` to install SearXNG.

**Use Jev** opens a separate task form. Enter the starting URL and goal, then
choose **Run Jev**. This requires a separately installed
[Jev service](https://github.com/jsherman999/jev_local_web_seatch-). Studio
requests an isolated browser with up to 12 decisions and a 120-second execution
budget. It polls the job and passes the final page text to the local model.
The preview and Jev use independent browser sessions.

Jev can click controls and submit forms. It sends observations and goals to
hosted providers and can spend credits. Use only trusted sites and authorized
actions. A public starting URL check cannot restrict later browser navigation.
Stop requests cancellation when a job ID is known. Actions already taken
may persist. Check Jev before retrying after a network failure. Studio
never automatically resubmits the job.

```bash
curl -fsS http://127.0.0.1:8776/ready
./scripts/check-search.sh http://127.0.0.1:8888
```

The default `STUDIO_JEV_URL` is `http://127.0.0.1:8776`. Set
`STUDIO_JEV_URL=` to hide Jev. If the service requires authentication, set
`JEV_API_TOKEN` privately on the Mac. Never include it in a prompt or URL.

### Optional OpenCode

Chat can draft code without executing anything. To enable **Run OpenCode**,
install OpenCode with `make opencode`, review its local providers and
permissions, and add an explicit list of trusted checkouts to the environment
file. For example, replace the sample names with existing repositories.

```ini
STUDIO_REPOS=~/src/one:~/src/two
```

Each checkout must have a distinct name, a `.git` directory and a resolved
path inside `LOCAL_AGENT_ALLOWED_ROOTS`. Only matching Studio providers are
offered in this mode. Each task calls `local_agent_task` in a new worktree
and branch. Include test instructions in the prompt. The result shows the
worktree path, status, diff summary and agent output. Review the actual changes
on the Mac. Deleting a chat does not remove worktrees or Jev jobs.

**Any device on the selected subnet can run these tasks when enabled.** A worktree isolates
edits but doesn't confine programs or file access. OpenCode runs with your
Mac account's privileges. Keep `STUDIO_REPOS` empty to disable it.

## Access and maintenance

- The LAN listener uses the first private IPv4 subnet on a macOS `en` interface.
  It checks the client address, Host and Origin when present. The UI and API
  do not require authentication. HTTP is unencrypted. Avoid
  public Wi-Fi, port forwarding and public tunnels.
- The Mac stores plaintext chats in
  `~/.local/share/local-agent/studio/sessions.sqlite3`. The database contains
  prompts, responses and source excerpts. Protect backups. For access only
  on the Mac, stop the LAN service and use `make web`.
- If the address changes, restart the service. If a phone cannot connect,
  check the subnet, Wi-Fi client isolation and the Mac firewall. The page
  should open directly and `curl -fsS http://127.0.0.1:8780/api/config`
  should return the model list without credentials.

```bash
# Restart after config or address changes
launchctl kickstart -k "gui/$(id -u)/com.local-agent.studio"

# Stop the login service and retire its plist while preserving chats
launchctl bootout "gui/$(id -u)/com.local-agent.studio"
mv ~/Library/LaunchAgents/com.local-agent.studio.plist ~/.local/share/local-agent/studio/
```

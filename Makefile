# Mac Studio local-agent setup. Run phases in order; each script is idempotent.
# `make poc` runs the same phases with the 24 GB profile (smaller models, no login agents),
# for trying the stack on a smaller Mac first. Skips `prep` (sudo, wired limit, pmset).
# make prep can install Homebrew before the calling shell has loaded .zprofile.
export PATH := $(HOME)/.local/bin:/opt/homebrew/bin:$(PATH)
.NOTPARALLEL:
.PHONY: all prep models search opencode claude verify verify-local test poc inkling web web-lan web-install web-boot
all: prep models search opencode claude verify
prep:     ; ./scripts/00-macos-prep.sh
models:   ; ./scripts/10-models.sh
search:   ; ./scripts/20-searxng.sh
opencode: ; ./scripts/30-opencode.sh
claude:   ; ./scripts/40-claude-code.sh
verify:   ; ./scripts/50-verify.sh
verify-local: ; ./scripts/50-verify.sh --local
inkling:  ; ./scripts/15-inkling.sh
web:      ; uv run --script studio/server.py
web-lan:  ; uv run --script studio/server.py --lan
web-boot: ; bash scripts/60-studio-boot.sh
web-install:
	@test ! -e /Library/LaunchDaemons/com.local-agent.studio.plist || { echo "LocalCode is installed at boot. Use make web-boot to update it."; exit 1; }
	uv run --quiet --script studio/server.py --help >/dev/null
	bash -c 'source scripts/lib.sh && need_macos && install_agent com.local-agent.studio'
test:
	uv run --no-project --python 3.12 tests/test_install.py
	uv run --script tests/test_offline.py
	python3 tests/test_inkling_server.py
	uv run --script tests/test_studio.py
poc:
	ENV_TEMPLATE=config/local-agent.mini-24gb.env.example INSTALL_LAUNCH_AGENTS=$${INSTALL_LAUNCH_AGENTS:-0} \
	  $(MAKE) models search opencode claude verify

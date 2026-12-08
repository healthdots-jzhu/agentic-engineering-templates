#!/usr/bin/env bash
# bootstrap.sh - set up a developer machine for the Agentic Engineering Playbook.
#
# Usage (from the repo root):
#   bash tools/agentic/bootstrap.sh            # install what's missing, asking before each group
#   bash tools/agentic/bootstrap.sh --yes      # install without asking
#   bash tools/agentic/bootstrap.sh --check    # only report what's missing
#   bash tools/agentic/bootstrap.sh --skip-components   # skip npm ci / dotnet restore / uv sync
#
# Supports macOS (Homebrew) and Linux/WSL2 (apt). On Windows, run it inside WSL2.
# Versions come from [tooling] in agentic.config.toml.

set -euo pipefail

YES=0
CHECK_ONLY=0
SKIP_COMPONENTS=0
for arg in "$@"; do
  case "$arg" in
    --yes|-y) YES=1 ;;
    --check) CHECK_ONLY=1 ;;
    --skip-components) SKIP_COMPONENTS=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg"; exit 2 ;;
  esac
done

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [[ -z "$REPO_ROOT" || ! -f "$REPO_ROOT/agentic.config.toml" ]]; then
  echo "Run this from inside the repo (agentic.config.toml must be at the repo root)." >&2
  exit 1
fi
cd "$REPO_ROOT"
AGENTIC=(python3 tools/agentic/agentic.py)

OS="$(uname -s)"
ARCH="$(uname -m)"
mkdir -p "$HOME/.local/bin"
export PATH="$HOME/.local/bin:$HOME/.dotnet:$HOME/.dotnet/tools:$PATH"

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok()   { printf '  ok       %s\n' "$*"; }
miss() { printf '  MISSING  %s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

confirm() {
  [[ $CHECK_ONLY -eq 1 ]] && return 1
  [[ $YES -eq 1 ]] && return 0
  read -r -p "  Install $1? [y/N] " reply
  [[ "$reply" =~ ^[Yy]$ ]]
}

pkg_install() {
  # pkg_install <brew-formula> <apt-package>
  if [[ "$OS" == "Darwin" ]]; then
    have brew || { echo "Homebrew is required on macOS: https://brew.sh"; exit 1; }
    brew install "$1"
  else
    sudo apt-get update -y && sudo apt-get install -y "$2"
  fi
}

cfg() { "${AGENTIC[@]}" config get "$1"; }

# ---------------------------------------------------------------- 1. Python (needed to read config)
say "Python 3.11+"
if have python3 && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  ok "python3 $(python3 -V 2>&1 | cut -d' ' -f2)"
else
  miss "python3 >= 3.11"
  if [[ "$OS" == "Darwin" ]]; then
    if confirm "Python 3.12"; then brew install python@3.12; else [[ $CHECK_ONLY -eq 1 ]] || exit 1; fi
  else
    cat <<'MSG'
  The harness needs Python 3.11+ available as `python3`. Ubuntu 22.04 / Debian 11 ship an older one.
  Options:
    - Ubuntu 24.04+ / Debian 12+:  sudo apt-get install -y python3 python3-venv
    - Ubuntu 22.04:  sudo add-apt-repository ppa:deadsnakes/ppa && sudo apt-get install -y python3.12 python3.12-venv
                     then make python3 point to 3.12, e.g.:
                     mkdir -p ~/.local/bin && ln -sf "$(command -v python3.12)" ~/.local/bin/python3
  Re-run this script afterwards.
MSG
    exit 1
  fi
fi
if [[ $CHECK_ONLY -eq 1 ]] && ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
  echo "Python 3.11+ is required to continue the check."; exit 1
fi

NODE_MAJOR="$(cfg tooling.node_version)"
DOTNET_CHANNEL="$(cfg tooling.dotnet_channel)"
GITLEAKS_VERSION="$(cfg tooling.gitleaks_version)"
KINDS="$("${AGENTIC[@]}" config get components | python3 -c 'import json,sys; print(" ".join(sorted({c.get("kind","") for c in json.load(sys.stdin)})))')"
SAST_ENABLED="$(cfg sast.enabled)"
EXTERNAL_ENABLED="$(cfg external_review.enabled)"

# ---------------------------------------------------------------- 1b. git identity and PATH
if [[ -z "$(git config user.name)" || -z "$(git config user.email)" ]]; then
  miss "git identity (needed for commits and justification records)"
  echo '  Run: git config --global user.name "Your Name" && git config --global user.email "you@company.com"'
  [[ $CHECK_ONLY -eq 1 ]] || exit 1
else
  ok "git identity: $(git config user.name) <$(git config user.email)>"
fi
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "  note: add ~/.local/bin to PATH in your shell profile";; esac

# ---------------------------------------------------------------- 2. Base tools
say "git, pipx, uv"
have git && ok "git $(git --version | cut -d' ' -f3)" || { miss git; confirm git && pkg_install git git; }
if have pipx; then ok "pipx"; else
  miss pipx
  if confirm pipx; then pkg_install pipx pipx; fi
fi
have pipx && [[ $CHECK_ONLY -eq 0 ]] && pipx ensurepath >/dev/null 2>&1 || true
if have uv; then ok "uv"; else
  miss uv
  if confirm "uv (Python package manager)"; then pipx install uv; fi
fi

# ---------------------------------------------------------------- 3. Node.js
if [[ "$KINDS" == *react-ts* || "$KINDS" == *node* || "$EXTERNAL_ENABLED" == "True" ]]; then
  say "Node.js $NODE_MAJOR"
  if have node && [[ "$(node -p 'process.versions.node.split(".")[0]')" -ge "$NODE_MAJOR" ]]; then
    ok "node $(node -v)"
  else
    miss "node >= $NODE_MAJOR"
    if confirm "Node.js $NODE_MAJOR via nvm"; then
      export NVM_DIR="$HOME/.nvm"
      if [[ ! -s "$NVM_DIR/nvm.sh" ]]; then
        curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
      fi
      # shellcheck disable=SC1091
      . "$NVM_DIR/nvm.sh"
      nvm install "$NODE_MAJOR"
      nvm alias default "$NODE_MAJOR"
    fi
  fi
fi

# ---------------------------------------------------------------- 4. .NET SDK
if [[ "$KINDS" == *dotnet* ]]; then
  say ".NET SDK $DOTNET_CHANNEL"
  if have dotnet && dotnet --list-sdks | grep -q "^${DOTNET_CHANNEL%%.*}\."; then
    ok "dotnet $(dotnet --version)"
  else
    miss ".NET SDK $DOTNET_CHANNEL"
    if confirm ".NET SDK $DOTNET_CHANNEL"; then
      if [[ "$OS" == "Darwin" ]]; then
        brew install --cask "dotnet-sdk@${DOTNET_CHANNEL%%.*}" || brew install --cask dotnet-sdk
      else
        curl -fsSL https://dot.net/v1/dotnet-install.sh -o /tmp/dotnet-install.sh
        bash /tmp/dotnet-install.sh --channel "$DOTNET_CHANNEL"
        PROFILE="$HOME/.bashrc"; [[ "${SHELL:-}" == */zsh ]] && PROFILE="$HOME/.zshrc"
        if ! grep -q 'DOTNET_ROOT' "$PROFILE" 2>/dev/null; then
          printf '\n# .NET SDK (agentic bootstrap)\nexport DOTNET_ROOT="$HOME/.dotnet"\nexport PATH="$HOME/.dotnet:$HOME/.dotnet/tools:$PATH"\n' >> "$PROFILE"
          ok "added DOTNET_ROOT and PATH to $PROFILE"
        fi
      fi
    fi
  fi
fi

# ---------------------------------------------------------------- 5. Security and coverage tools
say "gitleaks, semgrep, diff-cover, pre-commit"
if have gitleaks; then ok "gitleaks $(gitleaks version 2>/dev/null)"; else
  miss gitleaks
  if confirm "gitleaks $GITLEAKS_VERSION"; then
    if [[ "$OS" == "Darwin" ]]; then brew install gitleaks; else
      case "$ARCH" in x86_64|amd64) GL_ARCH=x64 ;; aarch64|arm64) GL_ARCH=arm64 ;; *) echo "Unsupported arch $ARCH"; exit 1 ;; esac
      TMP="$(mktemp -d)"
      curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_${GL_ARCH}.tar.gz" -o "$TMP/gl.tgz"
      tar -xzf "$TMP/gl.tgz" -C "$TMP" gitleaks
      install -m 0755 "$TMP/gitleaks" "$HOME/.local/bin/gitleaks"
      rm -rf "$TMP"
    fi
  fi
fi
for tool in pre-commit diff-cover; do
  if have "$tool"; then ok "$tool"; else miss "$tool"; confirm "$tool" && pipx install "$tool"; fi
done
if [[ "$SAST_ENABLED" == "True" ]]; then
  if have semgrep; then ok "semgrep $(semgrep --version 2>/dev/null)"; else miss semgrep; confirm semgrep && pipx install semgrep; fi
fi

# ---------------------------------------------------------------- 6. Agents
say "Claude Code and Codex CLI"
if have claude; then ok "claude $(claude --version 2>/dev/null | head -1)"; else
  miss "claude (Claude Code)"
  confirm "Claude Code (native installer)" && curl -fsSL https://claude.ai/install.sh | bash
fi
if [[ "$EXTERNAL_ENABLED" == "True" ]]; then
  CODEX_BIN="$(cfg external_review.binary)"
  if have "$CODEX_BIN"; then ok "codex $("$CODEX_BIN" --version 2>/dev/null | head -1)"; else
    miss "codex (external reviewer)"
    confirm "Codex CLI (npm global)" && npm install -g @openai/codex
  fi
fi

[[ $CHECK_ONLY -eq 1 ]] && { say "Check complete"; "${AGENTIC[@]}" doctor || true; exit 0; }

# ---------------------------------------------------------------- 7. Repo wiring
say "Repo wiring"
if ! grep -q "Agentic Engineering Playbook" .gitignore 2>/dev/null; then
  cat .gitignore.agentic >> .gitignore
  ok "appended .gitignore.agentic to .gitignore"
else
  ok ".gitignore already has playbook entries"
fi
mkdir -p .review
[[ -f .review/justified-findings.json ]] || echo '{ "justified_findings": [] }' > .review/justified-findings.json
pre-commit install && ok "pre-commit hooks installed"
"${AGENTIC[@]}" config validate

if [[ $SKIP_COMPONENTS -eq 0 ]]; then
  say "Component setup (agentic.config.toml -> components[].setup)"
  "${AGENTIC[@]}" setup
fi

say "Doctor"
"${AGENTIC[@]}" doctor || true

cat <<'EOF'

Next steps:
  1. Sign in:  claude          (first run opens the login flow)
               codex login     (only if external review is enabled)
  2. Open the repo in Claude Code:  claude
  3. Check the harness:  python3 tools/agentic/agentic.py task status
EOF

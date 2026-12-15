#!/usr/bin/env bash
# Install everything the playbooks need on this machine: macOS (Homebrew) or RHEL / Fedora / Rocky / Alma (dnf).
# Safe to run again. It does not use a virtual environment: it puts the Python packages into the same Python
# that runs ansible-playbook, which is what the playbooks use.
#
#   ./bootstrap.sh            install what is missing, then check it
#   ./bootstrap.sh --check    only check, change nothing
#
# Run it from the platform/ folder.
set -uo pipefail
cd "$(dirname "$0")"

check_only=0
[ "${1:-}" = "--check" ] && check_only=1

say()  { printf '\n==> %s\n' "$*"; }
ok()   { printf '   ok: %s\n' "$*"; }
warn() { printf '   WARNING: %s\n' "$*" >&2; }
die()  { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

sudo_cmd=""
[ "$(id -u)" -ne 0 ] && sudo_cmd="sudo"

os="$(uname -s)"
case "$os" in
  Darwin) kind=mac ;;
  Linux)
    if command -v dnf >/dev/null 2>&1; then kind=dnf
    elif command -v apt-get >/dev/null 2>&1; then kind=apt
    else kind=linux; fi ;;
  *) die "Unsupported system: $os. Use macOS or Linux." ;;
esac
say "System: $os ($kind), $(uname -m)"

# ---- 1. system packages ------------------------------------------------------------------------------------------
install_system_packages() {
  case "$kind" in
    mac)
      command -v brew >/dev/null 2>&1 || die "Homebrew is not installed. Install it from https://brew.sh, then run this again."
      brew list --formula ansible >/dev/null 2>&1 || brew install ansible
      command -v aws >/dev/null 2>&1 || brew install awscli
      ;;
    dnf)
      $sudo_cmd dnf install -y ansible-core python3-pip tar openssh-clients \
        || die "dnf could not install ansible-core. On RHEL the host must be registered (subscription-manager register) so the AppStream repository is available."
      command -v aws >/dev/null 2>&1 || $sudo_cmd dnf install -y awscli2 >/dev/null 2>&1 || true
      ;;
    apt)
      $sudo_cmd apt-get update -y && $sudo_cmd apt-get install -y ansible-core python3-pip tar openssh-client \
        || warn "apt could not install ansible-core; install ansible-core 2.16 or newer yourself."
      ;;
    linux)
      warn "No dnf or apt found. Install ansible-core 2.16 or newer, Python 3.10+, tar and ssh yourself."
      ;;
  esac
}

# ---- 2. find the Python that runs ansible-playbook ---------------------------------------------------------------
find_ansible() {
  # Homebrew first, so an old pip-installed Ansible earlier in PATH cannot shadow it.
  if [ "$kind" = mac ] && command -v brew >/dev/null 2>&1; then
    local p; p="$(brew --prefix)/bin/ansible-playbook"
    [ -x "$p" ] && { AP="$p"; return; }
  fi
  AP="$(command -v ansible-playbook || true)"
}

find_python() {
  PY=""
  local shebang
  shebang="$(head -1 "$AP" 2>/dev/null | sed 's/^#![[:space:]]*//')"
  case "$shebang" in
    /usr/bin/env\ *) PY="$(command -v "${shebang#/usr/bin/env }" || true)" ;;
    /*)              PY="${shebang%% *}" ;;
  esac
  if [ -z "$PY" ] || [ ! -x "$PY" ]; then
    PY="$("$AP" --version 2>/dev/null | grep -o '(/[^)]*python[^)]*)' | tail -1 | tr -d '()')"
  fi
  [ -n "$PY" ] && [ -x "$PY" ] || die "Could not work out which Python runs ansible-playbook ($AP)."
}

# ---- 3. python packages ------------------------------------------------------------------------------------------
pip_install() {
  # Try a plain install, then the flags newer distributions require. ansible-core and awscli come from the system.
  local req; req="$(mktemp)"
  grep -vE '^(ansible-core|awscli)|^#|^$' requirements.txt > "$req"
  if "$PY" -m pip install --quiet -r "$req" 2>/dev/null; then rm -f "$req"; return 0; fi
  if "$PY" -m pip install --quiet --break-system-packages -r "$req" 2>/dev/null; then rm -f "$req"; return 0; fi
  if "$PY" -m pip install --quiet --user --break-system-packages -r "$req"; then rm -f "$req"; return 0; fi
  rm -f "$req"; return 1
}

ensure_pip() {
  "$PY" -m pip --version >/dev/null 2>&1 && return 0
  [ "$check_only" -eq 1 ] && return 1
  case "$kind" in
    dnf)
      local v; v="$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
      $sudo_cmd dnf install -y "python${v}-pip" >/dev/null 2>&1 || $sudo_cmd dnf install -y python3-pip >/dev/null 2>&1 || true ;;
  esac
  "$PY" -m pip --version >/dev/null 2>&1 || "$PY" -m ensurepip --user >/dev/null 2>&1 || true
  "$PY" -m pip --version >/dev/null 2>&1
}

# ---- 4. run ------------------------------------------------------------------------------------------------------
if [ "$check_only" -eq 0 ]; then
  say "Installing system packages"
  install_system_packages
fi

find_ansible
[ -n "${AP:-}" ] || die "ansible-playbook is not installed. Run ./bootstrap.sh without --check."
find_python

say "Checking ansible-core"
ver="$("$AP" --version | head -1 | grep -oE '[0-9]+\.[0-9]+' | head -1)"
maj="${ver%%.*}"; min="${ver#*.}"
if [ "$maj" -lt 2 ] || { [ "$maj" -eq 2 ] && [ "$min" -lt 16 ]; }; then
  die "ansible-core $ver is too old (need 2.16 or newer). Another Ansible earlier in your PATH may be shadowing the new one: $AP. Remove it (pip uninstall ansible ansible-core) or put the new one first."
fi
ok "ansible-core $ver at $AP"
ok "python: $PY ($("$PY" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])'))"
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
  || warn "Python is older than 3.10; ansible-core 2.16 and newer need 3.10+."

if [ "$check_only" -eq 0 ]; then
  say "Installing Python packages into $PY"
  ensure_pip || die "pip is not available for $PY."
  pip_install || die "pip could not install the Python packages into $PY."
fi

say "Checking Python packages"
"$PY" -c "import boto3, botocore, kubernetes, yaml, jmespath, bcrypt, cryptography" \
  || die "A Python package is missing in $PY. Run ./bootstrap.sh without --check."
"$PY" -c "import bcrypt; bcrypt.hashpw(b'x', b'\$2b\$12\$' + b'a' * 21 + b'O')" || die "bcrypt does not work in $PY."
ok "boto3, kubernetes, PyYAML, jmespath, bcrypt, cryptography"

say "Checking command-line tools"
for t in tar ssh-keygen; do
  command -v "$t" >/dev/null 2>&1 && ok "$t" || die "$t is missing."
done
if command -v aws >/dev/null 2>&1; then ok "aws $(aws --version 2>&1 | head -1)"; else warn "AWS CLI not found (needed to log in with SSO)."; fi

if [ "$check_only" -eq 0 ]; then
  say "Installing Ansible collections"
  gal="$(dirname "$AP")/ansible-galaxy"
  [ -x "$gal" ] || gal="$(command -v ansible-galaxy)"
  "$gal" collection install -r requirements.yml || die "Could not install the Ansible collections."
fi

say "Done"
echo "Next:"
echo "  export AWS_PROFILE=<your profile> AWS_REGION=<region>   # after: aws sso login --profile <your profile>"
echo "  ansible-playbook playbooks/41-policy-check.yml"
echo "  ansible-playbook playbooks/00-preflight.yml"
case "$kind:$PY" in
  dnf:*|apt:*|linux:*) case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "  (add \$HOME/.local/bin to PATH if 'aws' or 'ansible' is not found)";; esac ;;
esac
if [ "$kind" = mac ]; then
  case "$AP" in "$(command -v ansible-playbook)") ;; *) warn "Another ansible-playbook comes first in your PATH. Use $AP, or put $(dirname "$AP") first in PATH.";; esac
fi

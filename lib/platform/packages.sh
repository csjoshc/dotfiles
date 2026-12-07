#!/usr/bin/env bash
# Shared Ubuntu package installer for WSL and native Linux.
# apt owns system packages; upstream tools live in ~/.local/bin. Never replace
# an incompatible command found on PATH: ask its owner to upgrade/remove it.
# Keep the existing WSL package manifest until native Linux bootstrap selects its own.

linux_package_error() { printf 'packages: %s\n' "$*" >&2; }

linux_platform() {
  local ID VERSION_ID
  # shellcheck source=/etc/os-release
  . "${LINUX_OS_RELEASE:-/etc/os-release}" || return
  [[ $ID == ubuntu && ${VERSION_ID%%.*} -ge 24 ]] || {
    linux_package_error 'Ubuntu 24.04 or newer is required'; return 1;
  }
  case $(uname -m) in
    x86_64) LINUX_ARCH=x86_64; LINUX_RUST=x86_64; LINUX_GO=amd64; LINUX_NODE=x64 ;;
    aarch64|arm64) LINUX_ARCH=arm64; LINUX_RUST=aarch64; LINUX_GO=arm64; LINUX_NODE=arm64 ;;
    *) linux_package_error "unsupported architecture: $(uname -m) (use x86_64 or arm64 Ubuntu)"; return 1 ;;
  esac
}

linux_command() {
  local path
  path=$(command -v "$1") || return 1
  case $path in /mnt/[a-zA-Z]/*|*.exe|*.cmd|*.bat) return 1 ;; esac
  [[ -x $path ]]
}

# Package checks run in noninteractive Bash, which never sources the user's
# zshrc. Reuse an existing nvm default rather than installing a second provider.
linux_runtime_path() {
  export PATH="$HOME/.local/bin:$PATH"
  if ! linux_command node; then
    export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
    if [[ -s $NVM_DIR/nvm.sh ]]; then
      local nounset=0 result=0
      [[ $- != *u* ]] || nounset=1
      set +u
      if . "$NVM_DIR/nvm.sh" --no-use && nvm use --silent default >/dev/null; then :
      else result=1; fi
      ((!nounset)) || set -u
      if ((result)); then
        linux_package_error 'existing nvm has no working default; run nvm install --lts and select its default before rerunning'
        return 1
      fi
    fi
  fi
}

# Gitleaks release builds run their regex engine as WebAssembly, which an arm64 CPU without LSE
# atomics (a Pi 400) interprets: 45 s per start. Record: docs/decisions/setup-packs.md.
linux_cpu_lacks_lse() {
  [[ ${LINUX_ARCH-} == arm64 ]] && ! grep -Eqs '^Features.* atomics( |$)' "${LINUX_CPUINFO:-/proc/cpuinfo}"
}

# 0 compatible, 1 missing, 2 incompatible. No installer runs during probes.
linux_probe() {
  local name=$1 minimum=$2 path=${3:-$1} output version version_arg=--version
  linux_command "$path" || return 1
  [[ $name != gitleaks ]] || version_arg=version
  if ! output=$("$path" "$version_arg" 2>&1); then
    linux_package_error "$name cannot run; repair or remove $(command -v "$path")"; return 2
  fi
  if [[ $output =~ ([0-9]+\.[0-9]+\.[0-9]+) ]]; then version=${BASH_REMATCH[1]};
  elif [[ $output =~ ([0-9]+\.[0-9]+) ]]; then version=${BASH_REMATCH[1]}.0;
  else version=unknown; fi
  if [[ $version == unknown ]] || [[ $(printf '%s\n' "$minimum" "$version" | sort -V | head -n1) != "$minimum" ]] ||
     [[ $name == yq && $output != *mikefarah/yq* ]] ||
     [[ $name == node && ${version%%.*} != 22 && ${version%%.*} != 24 ]]; then
    linux_package_error "$name $version at $(command -v "$path") is incompatible; upgrade its existing provider or remove it, then rerun (required minimum $minimum; Node must be LTS 22/24)"
    return 2
  fi
  # Only a build with the wasm engine holds its module path.
  if [[ $name == gitleaks ]] && linux_cpu_lacks_lse && grep -qF wasilibs/go-re2 -- "$(command -v "$path")"; then
    linux_package_error "gitleaks at $(command -v "$path") runs its regex engine as WebAssembly, which an arm64 CPU without LSE atomics interprets (tens of seconds per start); remove it, then rerun to build one that uses Go's regexp"
    return 2
  fi
}

linux_base_ready() {
  local name arg
  for name in cc make cmake ninja tar gzip unzip curl git git-lfs gh jq zsh tmux rg fdfind python3; do
    arg=--version
    [[ $name != tmux ]] || arg=-V
    [[ $name != unzip ]] || arg=-v
    if ! linux_command "$name" || ! "$name" "$arg" >/dev/null 2>&1; then
      linux_package_error "Linux base command $name missing/broken; repair its Ubuntu apt package then rerun"; return 1
    fi
  done
}

linux_apt_missing() {
  local package state
  while IFS= read -r package; do
    [[ -n $package && $package != \#* ]] || continue
    state=$(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null) || state=''
    [[ $state == installed ]] || printf '%s\n' "$package"
  done < "${LINUX_PACKAGE_DIR:-$REPO/wsl}/packages.apt"
}

linux_destination_free() {
  [[ ! -e $HOME/.local/bin/$1 && ! -L $HOME/.local/bin/$1 ]] || {
    linux_package_error "refusing to replace $HOME/.local/bin/$1; repair/remove it then rerun"; return 1;
  }
}

linux_download() { curl --fail --location --silent --show-error --proto '=https' --tlsv1.2 --connect-timeout 15 --max-time 300 "$1" -o "$2"; }

# GitHub's record of a repository's newest release, or of the one a tag names.
linux_release_metadata() {
  local url=tags/$2
  [[ $2 != latest ]] || url=latest
  linux_download "https://api.github.com/repos/$1/releases/$url" "$3"
}

# All payloads require a SHA256 from their official HTTPS release metadata.
# Fail closed if the provider removes digest metadata; never run install scripts.
linux_release_install() (
  set -euo pipefail
  local name=$1 minimum=$2 repo=$3 tag=$4 pattern=$5 layout=$6 tmp asset url digest source root
  local selected=()
  # Callers use this function in conditional lists, which disable Bash errexit
  # throughout the function. Every fallible operation must propagate explicitly.
  tmp=$(mktemp -d) || return
  trap 'rm -rf -- "$tmp"' EXIT
  if [[ $repo == nodejs ]]; then
    linux_download https://nodejs.org/dist/index.json "$tmp/meta" || return
  else
    linux_release_metadata "$repo" "$tag" "$tmp/meta" || return
  fi
  python3 - "$tmp/meta" "$repo" "$tag" "$pattern" "$LINUX_RUST" "$LINUX_GO" "$LINUX_NODE" "$LINUX_ARCH" > "$tmp/selected" <<'PY' || return
import json,re,sys
data=json.load(open(sys.argv[1])); repo,tag,pattern,rust,go,node,arch=sys.argv[2:]
if repo=='nodejs':
    tag=next(x['version'] for x in data if x['lts'] and x['version'].split('.')[0] in ('v22','v24'))
    asset=pattern.format(tag=tag,node=node)
    url=f'https://nodejs.org/dist/{tag}/{asset}'
    digest='node-checksums'
else:
    tag=data['tag_name']
    asset=pattern.format(tag=tag,version=tag.removeprefix('v'),rust=rust,go=go,node=node)
    a=next((a for a in data['assets'] if a['name']==asset),None)
    assert a, f'official release has no {asset}'
    url=a['browser_download_url']; digest=(a.get('digest') or '').removeprefix('sha256:')
    assert re.fullmatch('[0-9a-f]{64}',digest), f'official release lacks SHA256 for {asset}; install a checksummed release manually'
assert url.startswith('https://'), 'non-HTTPS release URL rejected'
print(asset);print(url);print(digest)
PY
  mapfile -t selected < "$tmp/selected" || return
  ((${#selected[@]} == 3)) || { linux_package_error "invalid release metadata for $name"; return 1; }
  asset=${selected[0]}; url=${selected[1]}; digest=${selected[2]}
  if [[ $digest == node-checksums ]]; then
    linux_download "${url%/*}/SHASUMS256.txt" "$tmp/checksums" || return
    digest=$(awk -v name="$asset" '$2 == name {print $1}' "$tmp/checksums") || return
    [[ $digest =~ ^[0-9a-f]{64}$ ]] || { linux_package_error "missing Node SHA256 for $asset"; return 1; }
  fi
  linux_download "$url" "$tmp/payload" || return
  printf '%s  %s\n' "$digest" "$tmp/payload" | sha256sum --check --status || {
    linux_package_error "checksum mismatch for $name; nothing installed"; return 1;
  }
  mkdir "$tmp/extract" || return
  case $layout in
    raw) cp "$tmp/payload" "$tmp/extract/$name" || return ;;
    gzip) gzip -dc "$tmp/payload" > "$tmp/extract/$name" || return ;;
    binary|tree)
      python3 - "$tmp/payload" "$tmp/extract" <<'PY' || return
import sys,tarfile
with tarfile.open(sys.argv[1]) as archive:
    archive.extractall(sys.argv[2],filter='data')
PY
      ;;
    *) linux_package_error "unsupported release layout: $layout"; return 1 ;;
  esac
  if [[ $layout == tree ]]; then
    root=$(find "$tmp/extract" -mindepth 1 -maxdepth 1 -type d -print -quit) || return
    [[ -n $root && -f $root/bin/$name ]] || { linux_package_error "invalid $name release layout"; return 1; }
    source=$root/bin/$name
  else
    source=$(find "$tmp/extract" -type f -name "$name" -print -quit) || return
    [[ -n $source ]] || { linux_package_error "missing $name in release archive"; return 1; }
    chmod +x "$source" || return
  fi
  linux_probe "$name" "$minimum" "$source" || return 1
  mkdir -p "$HOME/.local/bin" || return
  linux_destination_free "$name" || return
  if [[ $layout == tree ]]; then
    if [[ $name == node ]]; then
      for asset in npm npx; do
        [[ ! -e $HOME/.local/bin/$asset && ! -L $HOME/.local/bin/$asset ]] || { linux_package_error "$asset destination exists; repair it then rerun"; return 1; }
      done
    fi
    mkdir -p "$HOME/.local/share/bootstrap" || return
    [[ ! -e $HOME/.local/share/bootstrap/$name ]] || { linux_package_error "orphaned $name installation; inspect ~/.local/share/bootstrap/$name"; return 1; }
    mv "$root" "$HOME/.local/share/bootstrap/$name" || return
    ln -s "$HOME/.local/share/bootstrap/$name/bin/$name" "$HOME/.local/bin/$name" || return
    if [[ $name == node ]]; then
      for asset in npm npx; do
        ln -s "$HOME/.local/share/bootstrap/node/bin/$asset" "$HOME/.local/bin/$asset" || return
      done
    fi
  else
    install -m 755 "$source" "$HOME/.local/bin/$name" || return
  fi
)

# The release tag built on Go's regexp where linux_cpu_lacks_lse. The build directory is off /tmp
# (a tmpfs on a 4 GiB host) and removed whole, so no toolchain or cache stays on the host.
linux_gitleaks_source_install() (
  set -euo pipefail
  local minimum=$1 repo=$2 tag=$3 cache=${XDG_CACHE_HOME:-$HOME/.cache} work staged=
  local selected=()
  # Before the build, which takes minutes on such a host.
  linux_destination_free gitleaks || return
  mkdir -p "$cache" || return
  work=$(mktemp -d "$cache/gitleaks-build.XXXXXX") || return
  # Go's module cache is read-only.
  trap '[[ -z $staged ]] || rm -f -- "$staged"; chmod -R u+w -- "$work"; rm -rf -- "$work"' EXIT
  linux_release_metadata "$repo" "$tag" "$work/release" || return
  linux_download 'https://go.dev/dl/?mode=json' "$work/downloads" || return
  python3 - "$work/release" "$work/downloads" "$LINUX_GO" > "$work/selected" <<'PY' || return
import json,re,sys
tag=json.load(open(sys.argv[1]))['tag_name']
assert re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+',tag), f'unexpected release tag {tag!r}'
go=next(r for r in json.load(open(sys.argv[2])) if r['stable'])
f=next((f for f in go['files'] if (f['os'],f['arch'],f['kind'])==('linux',sys.argv[3],'archive')),None)
assert f and re.fullmatch('go[0-9A-Za-z.-]+',f['filename']), f"go.dev lists no {go['version']} archive for linux-{sys.argv[3]}"
assert re.fullmatch('[0-9a-f]{64}',f['sha256']), f"go.dev lists no SHA256 for {f['filename']}"
print(tag);print(f['filename']);print(f['sha256'])
PY
  mapfile -t selected < "$work/selected" || return
  ((${#selected[@]} == 3)) || { linux_package_error 'invalid metadata for the gitleaks source build'; return 1; }
  tag=${selected[0]}
  linux_download "https://go.dev/dl/${selected[1]}" "$work/go.tar.gz" || return
  printf '%s  %s\n' "${selected[2]}" "$work/go.tar.gz" | sha256sum --check --status || {
    linux_package_error 'checksum mismatch for the Go toolchain; nothing installed'; return 1;
  }
  tar -xzf "$work/go.tar.gz" -C "$work" || return
  mkdir "$work/tmp" || return
  printf 'building gitleaks %s from source with %s; this takes minutes on a small host\n' "${tag#v}" "${selected[1]%%.linux-*}"
  # Go also keeps temporary files and run counters outside its caches: those stay in $work too.
  # No build tag selects Go's regexp, and no cgo links statically, as the release does.
  # The caller's Go settings stay out: they could turn off the checksum database or add the release's tag.
  CGO_ENABLED=0 GOPATH=$work/gopath GOCACHE=$work/gocache GOBIN=$work/bin GOTMPDIR=$work/tmp XDG_CONFIG_HOME=$work/config \
    GOENV=off GOMODCACHE=$work/gopath/pkg/mod GOROOT= GOFLAGS= GOSUMDB=sum.golang.org GOPROXY=https://proxy.golang.org,direct GONOSUMDB= GOPRIVATE= GONOPROXY= GOINSECURE= \
    "$work/go/bin/go" install -ldflags "-s -w -X=github.com/zricethezav/gitleaks/v8/version.Version=${tag#v}" \
    "github.com/zricethezav/gitleaks/v8@$tag" || return
  linux_probe gitleaks "$minimum" "$work/bin/gitleaks" || return 1
  # Again: the build took minutes, and another run may have installed one meanwhile.
  linux_destination_free gitleaks || return
  mkdir -p "$HOME/.local/bin" || return
  # Publish atomically so a command installed after the check cannot be overwritten.
  staged=$(mktemp "$HOME/.local/bin/.gitleaks.XXXXXX") || return
  install -m 755 "$work/bin/gitleaks" "$staged" || return
  if ! ln -T -- "$staged" "$HOME/.local/bin/gitleaks"; then
    linux_destination_free gitleaks
    return 1
  fi
)

linux_package_preflight() {
  linux_runtime_path || return
  local name minimum repo tag asset layout result
  while IFS='|' read -r name minimum repo tag asset layout; do
    [[ -n $name && $name != \#* ]] || continue
    if linux_probe "$name" "$minimum"; then :; else
      result=$?; [[ $result == 1 ]] || return "$result"
    fi
  done < "${LINUX_PACKAGE_DIR:-$REPO/wsl}/packages.tsv"
}

linux_install_packages() {
  linux_platform || return
  export PATH="$HOME/.local/bin:$PATH"
  linux_package_preflight || return
  local missing=() name minimum repo tag asset layout route plan
  mapfile -t missing < <(linux_apt_missing)
  if ((${#missing[@]})); then
    if ((DRY)); then printf 'would apt install: %s\n' "${missing[*]}";
    else
      local elevate=()
      if ((EUID != 0)); then
        linux_command sudo || { linux_package_error 'sudo is required to install Ubuntu packages'; return 1; }
        elevate=(sudo)
      fi
      "${elevate[@]}" apt-get update || return
      "${elevate[@]}" apt-get install -y -- "${missing[@]}" || return
    fi
  fi
  if (( ! DRY )); then
    linux_base_ready || return
    if ! linux_command fd; then
      [[ ! -e $HOME/.local/bin/fd && ! -L $HOME/.local/bin/fd ]] || { linux_package_error 'fd destination exists; repair it then rerun'; return 1; }
      mkdir -p "$HOME/.local/bin" || return
      ln -s "$(command -v fdfind)" "$HOME/.local/bin/fd" || return
    fi
  fi
  while IFS='|' read -r name minimum repo tag asset layout; do
    [[ -n $name && $name != \#* ]] || continue
    if linux_probe "$name" "$minimum"; then continue; fi
    route=$repo plan="install $name"
    if [[ $name == gitleaks ]] && linux_cpu_lacks_lse; then route=source plan="build $name from source"; fi
    if ((DRY)); then printf 'would %s (%s, minimum %s)\n' "$plan" "$repo" "$minimum"; continue; fi
    case $route in
      uv) uv tool install pre-commit || return ;;
      npm)
        linux_command npm || { linux_package_error 'Linux npm is required; repair your Node installation'; return 1; }
        linux_destination_free "$name" || return
        NPM_CONFIG_MINIMUM_RELEASE_AGE="${NPM_CONFIG_MINIMUM_RELEASE_AGE:-7}" \
          npm install -g --prefix "$HOME/.local" --no-audit --no-fund --ignore-scripts --loglevel=error "$asset@>=$minimum" || return
        ;;
      source) linux_gitleaks_source_install "$minimum" "$repo" "$tag" || return ;;
      *) linux_release_install "$name" "$minimum" "$repo" "$tag" "$asset" "$layout" || return ;;
    esac
    hash -r
    linux_probe "$name" "$minimum" || { linux_package_error "$name installation did not provide a compatible command"; return 1; }
  done < "${LINUX_PACKAGE_DIR:-$REPO/wsl}/packages.tsv"
  if (( ! DRY )); then
    linux_command npm && npm --version >/dev/null 2>&1 || { linux_package_error 'Linux npm missing/broken; repair your Node installation'; return 1; }
  fi
}

linux_status_packages() {
  linux_platform || return
  linux_runtime_path || return
  local failed=0 name minimum repo tag asset layout package
  linux_base_ready || failed=1
  while IFS= read -r package; do printf 'missing apt package: %s\n' "$package"; failed=1; done < <(linux_apt_missing)
  while IFS='|' read -r name minimum repo tag asset layout; do
    [[ -n $name && $name != \#* ]] || continue
    if linux_probe "$name" "$minimum"; then printf 'ok %s\n' "$name";
    else printf 'missing/incompatible %s (required %s)\n' "$name" "$minimum"; failed=1; fi
  done < "${LINUX_PACKAGE_DIR:-$REPO/wsl}/packages.tsv"
  linux_command npm && npm --version >/dev/null 2>&1 || { printf 'missing/broken Linux npm\n'; failed=1; }
  return "$failed"
}

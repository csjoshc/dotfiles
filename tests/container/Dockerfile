# The one image the container suites run in, through tests/container/run.sh. Native architecture.
# run.sh ships only the files this copies as the build context; container_run_test.py reads the
# COPY lines to check that.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
# python-is-python3: windows/tests/run.ps1 calls `python`. libicu74: pwsh needs it.
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
      ca-certificates chafa curl git gzip jq less libicu74 locales procps python-is-python3 python3 \
      shellcheck tar tmux xdg-utils xz-utils zoxide zsh >/dev/null \
 && rm -rf /var/lib/apt/lists/*
# The digest pins the tag's multi-arch index; bump both together.
COPY --from=ghcr.io/astral-sh/uv:0.13.1@sha256:4a1f3666816dafadd20ceb71eac9a7d56d7ef30279f7d64048519ab901ada336 /uv /uvx /usr/local/bin/
# Hashes from the release's hashes.sha256; bump them with the version.
ARG PWSH=7.6.9
ARG PWSH_SHA256_ARM64=02eb9991af447c7e7fe881acde195961afd397c40b8eb1c2b3856b84ec2d85f2
ARG PWSH_SHA256_X64=1da6d6d6035d651f20e70ddee7c4c15ac6ab8b9fb40ee92240d91263f28a884b
RUN case $(dpkg --print-architecture) in \
      arm64) arch=arm64 sum=$PWSH_SHA256_ARM64 ;; \
      amd64) arch=x64 sum=$PWSH_SHA256_X64 ;; \
      *) echo "no pwsh build for $(dpkg --print-architecture)" >&2; exit 1 ;; \
    esac \
 && curl -fsSLo /tmp/pwsh.tar.gz "https://github.com/PowerShell/PowerShell/releases/download/v${PWSH}/powershell-${PWSH}-linux-${arch}.tar.gz" \
 && echo "$sum  /tmp/pwsh.tar.gz" | sha256sum -c --quiet - \
 && mkdir -p /opt/pwsh && tar -xzf /tmp/pwsh.tar.gz -C /opt/pwsh && rm /tmp/pwsh.tar.gz \
 && chmod +x /opt/pwsh/pwsh && ln -s /opt/pwsh/pwsh /usr/local/bin/pwsh
RUN useradd -m -s /bin/bash tester && install -d -o tester /opt/venv
USER tester
WORKDIR /home/tester
ENV PATH=/home/tester/.local/bin:$PATH
# node, fzf, yq and fresh from wsl/packages.tsv through the repo's own installer, so WSL and this image read one list.
COPY --chown=tester lib/platform/packages.sh wsl/packages.tsv /home/tester/pk/
RUN bash -c 'source pk/packages.sh; linux_platform; \
      while IFS="|" read -r name minimum repository tag asset layout; do \
        case $name in node|fzf|yq|fresh) linux_release_install "$name" "$minimum" "$repository" "$tag" "$asset" "$layout" && linux_probe "$name" "$minimum" || exit 1;; esac; \
      done < pk/packages.tsv' \
 && rm -rf pk
# lib/tools/edit_check.py runs these; the cooldown matches zsh/zshrc's UV_EXCLUDE_NEWER.
RUN UV_EXCLUDE_NEWER="1 week" uv tool install -q ruff && UV_EXCLUDE_NEWER="1 week" uv tool install -q mypy
# The dev group, so `uv run pytest` in a run finds it in sync and needs no network.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv
COPY --chown=tester pyproject.toml uv.lock /home/tester/project/
RUN cd project && uv sync -q --frozen && cd .. && rm -rf project

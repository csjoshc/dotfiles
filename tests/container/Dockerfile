# The one image the container suites run in, through tests/container/run.sh. Native architecture.
# run.sh ships only the files this copies as the build context; container_run_test.py reads the
# COPY lines to check that.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
# python-is-python3: windows/tests/run.ps1 calls `python`. libicu74: pwsh needs it.
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
      ca-certificates chafa curl git gzip jq less libicu74 locales procps python-is-python3 python3 \
      shellcheck tar tmux xz-utils zoxide zsh >/dev/null \
 && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /uvx /usr/local/bin/
ARG PWSH=7.6.9
RUN arch=$(dpkg --print-architecture | sed 's/amd64/x64/') \
 && mkdir -p /opt/pwsh \
 && curl -fsSL "https://github.com/PowerShell/PowerShell/releases/download/v${PWSH}/powershell-${PWSH}-linux-${arch}.tar.gz" | tar -xz -C /opt/pwsh \
 && chmod +x /opt/pwsh/pwsh && ln -s /opt/pwsh/pwsh /usr/local/bin/pwsh
RUN useradd -m -s /bin/bash tester && install -d -o tester /opt/venv
USER tester
WORKDIR /home/tester
ENV PATH=/home/tester/.local/bin:$PATH
# node, fzf and yq from wsl/packages.tsv through the repo's own installer, so WSL and this image read one list.
COPY --chown=tester wsl/lib/packages.sh wsl/packages.tsv /home/tester/pk/
RUN bash -c 'source pk/packages.sh; wsl_platform; \
      while IFS="|" read -r name minimum repository tag asset layout; do \
        case $name in node|fzf|yq) wsl_release_install "$name" "$minimum" "$repository" "$tag" "$asset" "$layout" && wsl_probe "$name" "$minimum" || exit 1;; esac; \
      done < pk/packages.tsv' \
 && rm -rf pk
# skills/hooks/edit_check.py runs these; the cooldown matches zsh/zshrc's UV_EXCLUDE_NEWER.
RUN UV_EXCLUDE_NEWER="1 week" uv tool install -q ruff && UV_EXCLUDE_NEWER="1 week" uv tool install -q mypy
# The dev group, so `uv run pytest` in a run finds it in sync and needs no network.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv
COPY --chown=tester pyproject.toml uv.lock /home/tester/project/
RUN cd project && uv sync -q --frozen && cd .. && rm -rf project

# Native Windows PolyStrata as the Windows local model default

## Goal

Make the fastest measured local inference setup the default for a bootstrapped Windows machine.

Keep llama.cpp available as a separately named runtime so users can choose either backend.

## Evidence

The same 14.66 GB GGUF and 131072-token context were measured on an RTX 4070 Ti SUPER.

PolyStrata v0.1.45-poly.8 on native Windows averaged 118 tok/s for short outputs, 3518 tok/s reading the long prompt, 8.4 seconds to first token, and 118 tok/s writing after the long prompt.

The same PolyStrata engine compiled inside WSL averaged 96 tok/s for short outputs, 2894 tok/s reading the long prompt, 10.2 seconds to first token, and 96 tok/s writing after the long prompt.

Native Windows PolyStrata is about 18–19% faster than the WSL build on the long prompt measures.

## Decision

On Windows, `qwen-38` will manage and use the native Windows PolyStrata server by default.

The existing WSL llama.cpp runtime will remain available as `qwen-38-llama`.

Mac behavior remains unchanged.

Windows and WSL agent clients will continue using the repo-managed OpenAI-compatible provider.

The Windows server will bind to loopback and WSL will reach it through WSL mirrored networking, avoiding a wildcard bind and a broad inbound firewall rule.

If mirrored networking is unavailable, setup must report the requirement clearly and leave the existing runtime usable rather than silently binding the server to the network.

## Runtime behavior

`qwen-38 up`, `stop`, `status`, `check`, `pull`, and `plan` manage the native Windows runtime on Windows.

`qwen-38-llama` exposes the existing llama.cpp behavior for users who want it explicitly.

The default model endpoint remains loopback port 8089 with the existing model id and 131072-token context.

The Windows server starts on demand and does not start a browser.

One runtime owns the default port at a time.

## Installation and state

The Windows bootstrap and `dt setup --local-llm` path install the pinned PolyStrata release and its Python dependencies under a user-local application directory.

The install downloads the official Windows engine asset for the pinned PolyStrata tag and does not place third-party source or binaries in the dotfiles repository.

The model stays outside the repository.
If a verified Windows copy exists, the runtime hard-links it into user-local model data; if only the WSL copy exists, the Windows server reads that verified file through its WSL UNC path instead of making another 14.66 GB copy.

The existing WSL llama.cpp model remains intact for the alternate runtime.

Repeated setup must detect the installed version, verify files, and resume or repair an incomplete install without downloading a second copy when the model is already present.

## Configuration ownership

`llm/provider.json` remains the source of the default endpoint, model id, and context consumed by harness configuration.

The Windows runtime owns the process lifecycle and model configuration.

The WSL CLI delegates Windows-default lifecycle commands to the Windows host and does not keep a second mutable server state.

`dt` reports the native runtime and networking requirement; applying setup must not silently restart WSL.

If `.wslconfig` is absent, setup may add the minimal mirrored-network setting and report that a WSL restart is required.

If `.wslconfig` exists with different settings, setup reports the required change and leaves the user's file untouched.

## Security and failure handling

The inference server listens on `127.0.0.1` only.

The installer uses a pinned release and verifies the downloaded engine against a recorded SHA-256 before extraction.

The server process is tracked by a per-user pid file and must be verified as the expected PolyStrata server before stop sends a signal.

Missing GPU support, missing mirrored networking, a hash mismatch, a port conflict, or a failed health check produces one actionable error and leaves the alternate llama.cpp runtime available.

No API key or network-wide listener is introduced.

## Validation

Unit coverage will exercise Windows-versus-Mac runtime selection, endpoint configuration, install path validation, pid ownership, and failure reporting.

The Windows runtime check will install or reuse the pinned engine, verify the server health endpoint and model id, and verify clean start and stop behavior.

The integration check will run a chat request and a tool-call round trip through the default CLI and OpenCode provider.

The existing benchmark will be rerun on the bootstrapped Windows default and compared with the recorded B1 numbers.

No tests will download multi-gigabyte model weights; setup tests will use a local fixture or a preinstalled runtime.

## Scope limits

This change does not alter the model quant, run issue 360 arm C, change the Mac runtime, or add third-party code to the repository.

The measured speed figures justify the Windows default only; they do not claim better answer quality.

The runtime switch and its rationale will be recorded in `docs/decisions.md`.

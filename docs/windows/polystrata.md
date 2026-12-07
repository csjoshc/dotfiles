# Set up PolyStrata on Windows

Use this procedure on the Windows inference host.
The model needs approximately 14.7 GB of storage.
If the source model is on a different volume, the installer makes a copy.

## Prepare WSL

1. Run `./bootstrap.ps1 -LocalLlm` from the checkout in PowerShell 7.
2. Wait for setup to install the WSL model and Windows runtime.
3. Check the message about mirrored networking.
4. If setup requests a WSL restart, close WSL sessions and run `wsl --shutdown` in PowerShell.
5. Start WSL again.

Setup does not replace an existing networking mode.
WSL clients need mirrored networking to reach the Windows loopback endpoint.
If your configuration uses another mode, resolve that setting before you start the server.

## Install the runtime

1. Run `qwen-38 check` in WSL to check the installation.
2. If the runtime is missing or incomplete, run `qwen-38 install` in WSL.
3. Wait for the installer to verify the model and download the pinned PolyStrata release.
4. Run `qwen-38 check` again.

The installer stores the runtime and model under `%LOCALAPPDATA%\local-llm`.
It verifies the release and model against the hashes in `llm/models.json`.
It uses the catalog model filename required by PolyStrata.

## Start and stop

1. Run `qwen-38 up` in WSL.
2. Run `qwen-38 status` to check the server.
3. Use an agent or another client configured for `http://127.0.0.1:8089/v1`.
4. Run `qwen-38 stop` when you finish.

The server listens on Windows loopback.
`qwen-38-llama` controls the WSL llama.cpp alternative.
Stop the active runtime before you start the other one.
If startup fails, check the message and the log in the runtime folder.

## qwen-40 (opt-in abliterated Qwen4)

`qwen-40` is a separate endpoint and does not change `qwen-38`.

1. Run `qwen-40 plan` in WSL to print the pinned repo, both shards and endpoint.
2. Run `qwen-40 pull` to download and verify the 16.16 GB trunk shard and 11.52 GB n-gram shard straight into Windows local storage.
3. Run `qwen-40 install` to install the pinned PolyStrata v0.2.20-poly.11 runtime and generate its config from `--custom-gguf`.
4. Run `qwen-40 up`, then `qwen-40 status` and `curl http://127.0.0.1:8090/v1/models`.
5. Run `qwen-40 stop` when you finish.

The runtime, model shards and state live under `%LOCALAPPDATA%\local-llm\qwen40\`.
The server aliases the model as `qwen-40`; clients must point at port 8090.
The n-gram shard stays in host RAM and the engine streams experts that do not fit in VRAM.
If startup fails, the engine message names the rejected file; stop and report it instead of switching engines silently.

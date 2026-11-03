# Deployment evidence

Use this when the change affects how a container or workload builds, starts, connects, or runs.
Choose checks for the behavior the change can break.

- A build or rendered manifest does not prove the resulting workload starts.
  Run the relevant artifact with representative configuration when startup is affected.
- When a chart change affects deployment or startup, install it in a representative cluster and verify the workload becomes available.
- Check that entrypoints can read and write their required paths under the intended user, mounts, and filesystem permissions.
- When an entrypoint writes into a base image path, inspect the existing path and verify the write using the intended image and permissions.
- Check that network selectors match the intended endpoints and that required traffic can pass.
  For a namespace selector using a custom label, verify the label is applied and test the required cross-pod traffic in an environment that enforces the policy.
- Exercise the operator's actual command when its behavior or dependencies change.

If the required runtime is unavailable, name the missing evidence and its impact.
Follow the project's established deployment and verification rules.

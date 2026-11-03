# Shared anti-patterns

Use the entries relevant to the change as investigation prompts.
A signal is not a finding: cite evidence and a concrete consequence before blocking.
Examples illustrate a failure; they do not mandate a stack or implementation.
Challenge examines the proposed design; ticket review checks the evidence and dependencies of a buildable slice.

## Contents

- AP-1 to AP-9: scope, architecture, and evidence
- AP-10 to AP-16: failures, ownership, and boundaries
- AP-17 to AP-27: integration and operational risks
- AP-28 to AP-31: trust, prerequisites, resources, and verification

## AP-1: Speculative architecture

**Risk:** A component or abstraction has no current requirement.

**Signals:**
- A component has no caller or data flow.
- Its only justification is a hypothetical future use.

**Probe:**
- Which current behavior needs it?
- What breaks if it is added later?

**Example:** A second service is added for a workload one process can handle.

**Response:** Build the smallest structure that meets the present need.

## AP-2: Post-hoc rationalization

**Risk:** A plan defends an existing implementation without checking the requested outcome.

**Signals:**
- The document describes code but makes no decision.
- Alternatives or known shortcomings are omitted.

**Probe:**
- What outcome must the design achieve?
- Does the current implementation satisfy it?

**Example:** A design document explains an existing queue without showing why it is needed.

**Response:** Assess the implementation against the actual requirement.

## AP-3: Ticket-closure loop

**Risk:** Tickets pass individually while the assembled behavior is unverified.

**Signals:**
- Acceptance criteria cover internals but not the user's outcome.
- A boundary failure is not described where it matters.

**Probe:**
- Which check proves the full requested flow?
- What happens when a dependency fails?

**Example:** A frontend and API pass separate tests but their payloads do not match.

**Response:** Verify the affected journey and its relevant boundaries.

## AP-4: Mixed responsibilities

**Risk:** One unit combines unrelated responsibilities in a way that makes change or verification difficult.

**Signals:**
- A change repeatedly touches unrelated logic.
- Tests need unrelated setup to exercise one behavior.

**Probe:**
- Which responsibilities actually change independently?
- Would a split simplify this change?

**Example:** One function validates input, manages a connection, and formats the UI.

**Response:** Split at a real responsibility boundary, not a line-count threshold.

## AP-5: Mock-validated integration

**Risk:** A substitute passes while the real boundary contract remains unverified.

**Signals:**
- The test exercises a mock but claims the integration works.
- The substitute's shape or failure behavior is not checked.

**Probe:**
- What verifies the substitute against the real contract?
- Which check fails if the provider changes?

**Example:** A fake API returns fields the actual service does not send.

**Response:** Validate the boundary against a trusted contract or real implementation.

## AP-6: Untestable abstraction

**Risk:** A proposed abstraction has no observable behavior or useful verification seam.

**Signals:**
- Its acceptance criterion only asserts that a type exists.
- Verification requires unrelated infrastructure without a reason.

**Probe:**
- What observable behavior does this abstraction provide?
- Can an existing interface verify it?

**Example:** A new manager class has no consumer or independently meaningful behavior.

**Response:** Specify the behavior first and choose the smallest useful seam.

## AP-7: Premature horizontal expansion

**Risk:** Work spreads across many layers before a useful path can be verified.

**Signals:**
- Every slice changes only one technical layer.
- No user or operator flow works until the final task.

**Probe:**
- What is the smallest end-to-end slice?
- Which dependency genuinely prevents it?

**Example:** All endpoints are scaffolded before one can be used by the client.

**Response:** Sequence coherent behavior when this reduces delivery risk.

## AP-8: Ceremony as rigor substitute

**Risk:** Process artifacts create a success claim without proving the outcome.

**Signals:**
- A gate checks document presence instead of behavior.
- The plan repeats the same criteria in several artifacts.

**Probe:**
- What failure would this step catch?
- Can existing evidence prove the same thing?

**Example:** A checklist passes although the operator command was never run.

**Response:** Remove redundant ceremony and verify the actual outcome.

## AP-9: Greenfield hallucination

**Risk:** The plan overlooks existing capabilities or relies on invented paths or interfaces.

**Signals:**
- A proposed module duplicates a real owner.
- Referenced names or signatures were not checked.

**Probe:**
- What existing code owns this behavior?
- Have the proposed paths and contracts been verified?

**Example:** A ticket creates a new package beside an existing implementation.

**Response:** Inspect the affected code and reuse its ownership where appropriate.

## AP-10: Silent failure suppression

**Risk:** A failure is hidden so callers or users cannot distinguish it from success.

**Signals:**
- An error is logged and ignored despite an incomplete operation.
- A fallback value is indistinguishable from a valid result.

**Probe:**
- What does the caller or user observe on failure?
- Can recovery proceed without losing information?

**Example:** A request timeout leaves a permanent loading indicator.

**Response:** Define observable failure and recovery behavior at the boundary.

## AP-11: Completion without evidence

**Risk:** A task is marked complete despite failed, missing, or non-load-bearing evidence.

**Signals:**
- A check is skipped but reported as passed.
- Assertions are weakened to match broken behavior.

**Probe:**
- Did the check actually run and assert the intended result?
- What required evidence remains missing?

**Example:** A collection-only test run is reported as passing tests.

**Response:** Report actual results and leave unresolved work visible.

## AP-12: Context loss

**Risk:** Work drifts from established scope or decisions as a session grows.

**Signals:**
- Later edits contradict a decision or duplicate an earlier change.
- A handoff relies on unstated session context.

**Probe:**
- Which constraints govern the next slice?
- Can a new implementer find the relevant decisions?

**Example:** A later ticket reintroduces an approach the plan rejected.

**Response:** Re-read the relevant evidence and preserve decisions in the handoff.

## AP-13: Missed project conventions

**Risk:** A plan overlooks existing code or tests that establish a relevant convention.

**Signals:**
- A similar existing interface is not considered.
- A new test uses incompatible fixtures without reason.

**Probe:**
- What existing code is closest to this change?
- Is there a reason to depart from it?

**Example:** A new endpoint invents an error format already defined by the API.

**Response:** Reuse the useful convention; do not copy an unsuitable pattern.

## AP-14: Unobservable orchestration

**Risk:** An operator cannot distinguish meaningful progress or failures from normal operation.

**Signals:**
- A scheduler silently drops a dependency.
- A parser discards an event needed to determine status.

**Probe:**
- How does the operator detect a failed step?
- Can a missing dependency be distinguished from completed work?

**Example:** A failed worker emits a status event the UI never displays.

**Response:** Expose the state and failures needed for the relevant operation.

## AP-15: Effects across a pure boundary

**Risk:** Effectful work violates a declared pure boundary or causes a concrete correctness or testability problem.

**Signals:**
- A calculation required to be deterministic reads the clock or network.
- The observed effect conflicts with a documented project boundary.

**Probe:**
- Is this boundary actually required to be pure?
- Can the calculation receive the needed value directly?

**Example:** A pricing calculation fetches a rate instead of receiving it.

**Response:** Move the effect or pass a value when needed; do not require a port by default.

## AP-16: Problematic resource construction

**Risk:** Resource creation at import or construction causes a lifecycle, failure-handling, or testability problem.

**Signals:**
- Importing a module opens a connection before errors can be handled.
- No owner closes a resource or controls its lifetime.

**Probe:**
- Who owns and closes the resource?
- Can the caller handle creation failure at the right time?

**Example:** Importing a command opens a database connection even for help output.

**Response:** Give resources clear ownership; inject or defer only when that solves the problem.

## AP-17: Unverified consumer contract

**Risk:** A changed producer or built artifact is tested without its affected consumer contract.

**Signals:**
- Package tests import source while consumers load the built artifact.
- The published export points to a path the build does not produce.

**Probe:**
- Which consumer uses the affected interface?
- What check exercises the artifact as that consumer sees it?

**Example:** A package builds successfully but a sibling cannot import its export.

**Response:** Exercise the affected consumer boundary when producer-only checks cannot prove it.

## AP-18: Completion contradicts evidence

**Risk:** A ticket or integration gate is complete while required evidence is missing or failing.

**Signals:**
- A claimed proof file does not exist.
- A required check failed or was skipped but status says complete.

**Probe:**
- What evidence supports each required result?
- Does the recorded status agree with that evidence?

**Example:** A gate is marked complete although its required smoke test failed.

**Response:** Keep status aligned with evidence and report any gap.

## AP-19: Missing cumulative verification

**Risk:** Slices pass independently while their combined effects or shared behavior are never verified.

**Signals:**
- A later change touches a flow validated only before the change.
- A dependency chain is assembled but no check crosses it.

**Probe:**
- Which earlier behavior can this slice affect?
- What cumulative check covers the shared boundary?

**Example:** Two migrations pass alone but fail when applied in sequence.

**Response:** Run the relevant integration and regression checks together.

## AP-20: Unverified runtime dependency

**Risk:** An affected runtime dependency is assumed to work but its interaction is not checked.

**Signals:**
- A new consumer references an existing service excluded from the run.
- Two services claim the same port or required configuration is missing.

**Probe:**
- Which services and settings does this flow actually use?
- What happens when the dependency is unavailable?

**Example:** A proxy points to an unchanged service that the startup path never starts.

**Response:** Verify the affected interaction and failure behavior, including unchanged dependencies.

## AP-21: Workaround and design drift

**Risk:** A workaround changes actual behavior while the supported design or default configuration misleads users.

**Signals:**
- An override silently changes the dependency graph.
- A supposedly active component has no role in any supported flow.

**Probe:**
- Which configuration is authoritative for each supported use?
- Does the retained alternative have a real consumer?

**Example:** The documented default starts an unused service while the working override bypasses it.

**Response:** Reconcile implementation and documentation; retain supported alternatives intentionally.

## AP-22: Runtime restrictions not exercised

**Risk:** Security or runtime restrictions prevent a workload from starting or accessing resources.

**Signals:**
- A read-only filesystem conflicts with an entrypoint write.
- A process lacks the permissions needed to bind or reach a dependency.

**Probe:**
- Which paths, ports, and services must the process access?
- Were those operations checked under the intended restrictions?

**Example:** An entrypoint writes configuration into a read-only directory.

**Response:** Verify startup and required access under the actual runtime settings.

## AP-23: Build or publish mistaken for runtime proof

**Risk:** A runtime-affecting artifact changes but verification stops at building or publishing it.

**Signals:**
- An image builds successfully without running its changed entrypoint.
- A release is declared healthy because its tag exists.

**Probe:**
- What verifies the artifact starts and performs its intended role?
- Which runtime conditions differ from the build environment?

**Example:** A published image fails immediately because its entrypoint lacks permission.

**Response:** Run the relevant artifact under representative conditions when the change affects runtime.

## AP-24: Temporary identifiers in durable artifacts

**Risk:** An artifact or identifier uses an opaque codename or temporary planning label instead of a name its audience can understand.

**Signals:**
- A persistent test or script includes a gate identifier.
- A configuration hardcodes a transient proof directory.
- A local output or code alias uses a codename that hides its purpose.

**Probe:**
- Will this name remain useful after the ticket closes?
- Should the artifact be local or retained as a feature-level check?
- Can the intended reader understand the name without private project history?

**Example:** A session refresh command is called `falcon` without a domain meaning.

**Response:** Name artifacts for their role; preserve meaningful domain names, required IDs, and existing public contracts.

## AP-25: Vendor-specific name for a shared contract

**Risk:** An identifier implies one provider although the declared or implemented contract supports several.

**Signals:**
- A proposed pluggable interface is named for its default vendor.
- Shared code is labeled as though it handles only one provider.

**Probe:**
- Does this name describe the shared role or a specific implementation?
- Does the contract actually support multiple providers?

**Example:** A multi-provider endpoint is named after the first provider.

**Response:** Use a role-based name for genuinely shared behavior; retain vendor names for vendor-specific code.

## AP-26: Operator entry point not exercised

**Risk:** A changed behavior or dependency is verified through a different path from the operator's actual entry point.

**Signals:**
- A service configuration changes beneath an unchanged wrapper.
- Tests invoke component commands that bypass the wrapper's options.

**Probe:**
- Which exact command will the operator run?
- Do its effects match the intended services or files?

**Example:** An explicit service test passes while the existing wrapper starts an unintended service.

**Response:** Exercise the real entry point and check its relevant effects.

## AP-27: Unverified existing-system facts

**Risk:** A plan depends on unverified facts about existing interfaces, paths, or runtime constraints.

**Signals:**
- A ticket names a symbol or option not found in the target version.
- A base image is assumed to contain a required tool.

**Probe:**
- Which facts are required for this change?
- Were they checked against the actual target environment?

**Example:** A health check uses a binary absent from the selected image.

**Response:** Inspect the relevant source or runtime and record load-bearing facts.

## AP-28: Trust boundary not protected

**Risk:** Input, authorization, or sensitive data crosses a boundary without the necessary controls.

**Signals:**
- A user-controlled path reaches a file reader without a permitted-root check.
- Authorization is assumed from frontend state.

**Probe:**
- Who controls this input or operation?
- What validates access and prevents unintended disclosure?

**Example:** An endpoint serves any file named in a request.

**Response:** Validate and authorize at the relevant trust boundary.

## AP-29: Unresolved prerequisite or decision

**Risk:** A slice cannot be implemented safely because a needed dependency or decision is missing.

**Signals:**
- A required service contract is neither available nor scheduled.
- Two tickets assume incompatible ownership.

**Probe:**
- What specifically blocks the next behavior?
- Can the decision be derived from existing code or an approved contract?

**Example:** A ticket calls an endpoint no dependency provides.

**Response:** Resolve or explicitly sequence the load-bearing prerequisite.

## AP-30: Unbounded resource use

**Risk:** A change can exhaust resources or violate an actual performance constraint.

**Signals:**
- Retries or queues grow without a limit.
- A user request loads an unbounded data set.

**Probe:**
- What bounds time, memory, concurrency, and retries?
- What observable behavior occurs when the limit is reached?

**Example:** A worker retries a permanent error forever.

**Response:** Set bounds and failure behavior where the workload requires them.

## AP-31: Unrunnable verification

**Risk:** A required check cannot execute in the environment where it is meant to run.

**Signals:**
- A command uses an absent tool or unsupported flag.
- Required paths or configuration are not available.

**Probe:**
- Which environment runs the check?
- Are its inputs, tools, and permissions available there?

**Example:** A container health check invokes a binary absent from its image.

**Response:** Verify the command and its prerequisites in the target environment.

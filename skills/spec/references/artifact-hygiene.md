# Names and documentation

Name code, documentation, local artifacts, and other outputs for their purpose or domain meaning.
Avoid opaque codenames, aliases, and temporary planning labels when a reader would need private context to understand them.
For example, use `refresh-session` instead of `falcon` for a session refresh command, and `stack-smoke.log` instead of `phase-7-proof.log` for its output.

Use established product names, domain terms, public identifiers, and required ticket or correlation IDs where they carry real meaning or preserve a contract.
Do not rename existing public interfaces or unrelated files solely for style; include all consumers when a requested rename is necessary.
For a genuinely shared interface, use a name that fits the supported implementations; retain provider names for provider-specific behavior.
Do not invent a generic abstraction solely to avoid a specific name.

When a change makes existing documentation inaccurate, name the affected documents and required updates in Scope, Notes, or a separate list if useful.
Inspect references to the changed surface; update relevant hits rather than every textual match.
See AP-24 and AP-25 in [the shared catalog](../../shared/ANTI_PATTERNS.md).

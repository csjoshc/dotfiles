# UI Evidence (Phase 3A)

## Contents

- When to capture
- In Cursor (IDE browser)
- Screen recording
- Screenshot requirements
- Ephemeral commit pattern
- Terminal agent
- Minimum UI evidence

## 3A: UI Evidence (frontend changes)

**Goal:** Make visual evidence of the changed UI accessible to reviewers when feasible.

Capture and inspect evidence of the relevant states when feasible. Record the route, viewport and claim supported; report a concrete blocker as a PR warning.

**When to capture:**
- Any visual change (new component, style change, theme change)
- Form/input changes (empty, filled, error states)
- Modal/dialog changes
- Navigation/flow changes
- Dark mode/light mode changes
- Responsive layout changes

**In Cursor (IDE browser available):**

```
Checklist:
- [ ] Navigate to the running app using browser tools (browser_navigate)
- [ ] Lock browser (browser_lock)
- [ ] Walk through each affected user flow, taking screenshots at key states
- [ ] For theme changes: capture both light and dark mode
- [ ] For form changes: show empty, filled, and error states
- [ ] For new components: show all visual states
- [ ] Unlock browser (browser_unlock)
- [ ] Include screenshots inline or link reviewer-accessible visual evidence from the PR body
```

**Screen recording (preferred for complex flows):**
```bash
# Use Chrome DevTools MCP or cursor's built-in recording
# Capture: full user flow from start to finish
# Include: all interactions, state changes, edge cases
```

**Screenshot requirements:**
1. Screenshot of change in default state (when feasible)
2. Dark mode screenshot if theme exists (when applicable)
3. Interactive states: empty → filled → error (when applicable)
4. Before/after comparison if refactoring

Use a reviewer-accessible attachment or artifact for screenshots; link it from the PR body.
The **ephemeral commit** pattern is an alternative when appropriate:

```bash
# The ephemeral commit pattern:
# 1. Commit evidence files to .evidence/ and push
# 2. Capture the commit SHA (use a SHA-pinned URL)
# 3. Remove .evidence/ in the next commit and push
# 4. Use raw.githubusercontent.com/{owner}/{repo}/{SHA}/.evidence/{file} in PR body
#
# The commit remains in branch history; check that reviewers can access the URL.
# Repository visibility and history changes can affect access.

# Step 1: Save screenshots to .evidence/ in the repo root
mkdir -p .evidence
cp /tmp/screenshot-dark.png .evidence/
cp /tmp/screenshot-light.png .evidence/

# Step 2: Force-add (overrides .gitignore) and commit
git add -f .evidence/
git commit -m "evidence: PR screenshots [skip ci]"

# Step 3: Capture the SHA and push
EVIDENCE_SHA=$(git rev-parse HEAD)
git push

# Step 4: Remove evidence and push again
git rm -r .evidence/
git commit -m "chore: remove evidence files"
git push

# Step 5: Build image URLs from the pinned SHA
# Pattern: https://raw.githubusercontent.com/{owner}/{repo}/{EVIDENCE_SHA}/.evidence/{filename}
# Example:
#   https://raw.githubusercontent.com/acme/app/a1b2c3d/.evidence/dashboard-dark.png

# Step 6: Add the resolved URLs to the existing PR body or linked evidence.
# Verify reviewer access and preserve the rest of the PR body.
```

> **Tip:** Add `.evidence/` to `.gitignore` so evidence files are ignored by default.
> The flow uses `git add -f` to override the ignore for the ephemeral commit.

**In terminal agent (no IDE browser):**

```bash
# Start the dev server if feasible
agent-browser --session pr-evidence --allowed-domains localhost open http://localhost:3000/<route>
agent-browser --session pr-evidence screenshot "$TMPDIR/<feature>-default.png"
agent-browser --session pr-evidence set media dark && agent-browser --session pr-evidence screenshot "$TMPDIR/<feature>-dark.png"
agent-browser --session pr-evidence record start "$TMPDIR/<feature>-flow.webm"   # complex flows
agent-browser --session pr-evidence close
# Then use a reviewer-accessible attachment or artifact.
```

**Useful UI evidence:**
1. Screenshot of the change in default state (when feasible)
2. If dark mode exists: both themes shown (when applicable)
3. If interactive: key interaction states documented (when applicable)
4. Screen recording for complex flows (RECOMMENDED)

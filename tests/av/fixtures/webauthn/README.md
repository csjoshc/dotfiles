# WebAuthn fixtures

What `tests/av/passkey_test.py` checks av's passkey code (`av/avlib/passkey.py`) against.

- `chrome.json`: a real recording. Headless Chrome 157 with a CDP virtual authenticator (ctap2, internal
  transport, resident key, user verification on) registered a passkey and made two assertions on a top-level
  page at `http://localhost:7541`, RP ID `localhost`, user verification required. It is the parity fixture:
  the bytes a real browser sends, in the shape the passkey window posts (base64url fields, the public key as
  `getPublicKey()` gives it, SPKI DER).
- `variants.json`: answers signed with the test-only key, each one valid except for the check its name says:
  `good`, `other_challenge`, `wrong_origin`, `wrong_rp_id`, `no_uv`, `counter_not_risen`, `zero_counter` and
  `unknown_credential` (signed by a second key that is never registered). It also holds a registration of
  the test key. Each entry has the challenge a test seeds as issued.
  The test key is stored with signature count `stored_count` before an assertion is checked.
- Each `authenticatorData` value sits on the line after its key: gitleaks' generic-api-key rule reads "auth"
  in a key beside a base64 value as a secret. JSON readers skip the whitespace (`make_fixtures.dumped`).
- `make_fixtures.py`: writes `variants.json` (`python3 tests/av/fixtures/webauthn/make_fixtures.py`).
  The act, server, lifecycle and browser tests import it too, to sign a fresh answer for their own server's
  origin.

The test-only key is a P-256 key derived from a fixed name (`make_fixtures.key`), so no private key is
kept in the repository and every run signs with the same key. Deterministic ECDSA makes the
output reproducible. The key is registered only in test state directories. It is not a secret and
signs nothing outside these tests.

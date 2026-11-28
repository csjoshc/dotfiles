"""Inline client for the AV passkey window."""

# The passkey window's script: it runs the WebAuthn ceremony its challenge is for, once on load and again on
# the button, and posts the browser's answer to the address it is at. A browser that cannot use a passkey
# here posts why, so the board's dialog says it instead of waiting the challenge out; a cancelled prompt
# posts nothing and can be tried again while the challenge is good.
PASSKEY_JS = """
const { purpose, options } = JSON.parse(document.body.dataset.avPasskey);
const said = document.querySelector("#said");
const go = document.querySelector("#go");
const b64 = (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\\+/g, "-").replace(/\\//g, "_").replace(/=+$/, "");
const unb64 = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
const ids = (list) => list.map((c) => ({ ...c, id: unb64(c.id) }));
const asserted = async (o) => {
  const c = await navigator.credentials.get({ publicKey: { ...o, challenge: unb64(o.challenge), allowCredentials: ids(o.allowCredentials) } });
  const r = c.response;
  return { id: b64(c.rawId), clientDataJSON: b64(r.clientDataJSON), authenticatorData: b64(r.authenticatorData),
    signature: b64(r.signature), userHandle: r.userHandle ? b64(r.userHandle) : null };
};
const created = async (o) => {
  const c = await navigator.credentials.create({ publicKey: { ...o, challenge: unb64(o.challenge),
    user: { ...o.user, id: unb64(o.user.id) }, excludeCredentials: ids(o.excludeCredentials) } });
  const r = c.response;
  return { id: b64(c.rawId), clientDataJSON: b64(r.clientDataJSON), authenticatorData: b64(r.getAuthenticatorData()),
    publicKey: b64(r.getPublicKey()), publicKeyAlgorithm: r.getPublicKeyAlgorithm() };
};
const answer = async (body) => {
  const r = await fetch(location.pathname, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (r.ok) return;
  const got = await r.json().catch(() => null);
  throw new Error(got?.done === false && typeof got.said === "string" ? got.said : `the server answered ${r.status}`);
};
const run = async () => {
  go.disabled = true;
  said.textContent = "Waiting for your passkey…";
  let made;
  try {
    made = purpose === "register"
      ? { assertion: options.enrol ? await asserted(options.enrol) : null, credential: await created(options.publicKey) }
      : await asserted(options);
  } catch (e) {
    if (e.name === "NotAllowedError" || e.name === "AbortError") {
      said.textContent = "No passkey was used. Try again, or close this window.";
      go.disabled = false;
      return;
    }
    made = { error: `${e.name}: ${e.message}` };
  }
  try {
    await answer(made);
    said.textContent = made.error ? `This browser cannot use a passkey here (${made.error}).` : "Done: the board says what came of it.";
    if (!made.error) setTimeout(() => window.close(), 1500);
  } catch (e) {
    said.textContent = `The answer was not taken: ${e.message}`;
  }
};
go.addEventListener("click", run);
run();
"""

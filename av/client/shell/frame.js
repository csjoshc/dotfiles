// The frame's handshake: whether its bridge arrived, and when it does not, which hop failed. The
// page itself came from the shell port, so the hops after it are the content port and the bridge it
// serves, the kinds `dt remote --check` tells apart.

const READY_WAIT_MS = 1000;
// A cold app may start late: retry its frame for about a minute, then leave the line.
const RETRY_MS = 2000;
const RETRY_MAX = 20;

export function frameWatch(frame, origin, unavailable, reload) {
  const said = unavailable.textContent;
  const shellPort = location.port;
  const contentPort = new URL(frame.dataset.src).port;
  let waiting = 0;
  let retry = 0;
  let retries = 0;
  let load = 0;
  let downSeen = false;
  // A load or a `ready` ends the wait it belongs to: its diagnosis, if one is under way, is stale.
  const stop = () => { load += 1; clearTimeout(waiting); waiting = 0; clearTimeout(retry); retry = 0; };
  const probe = (path) => fetch(new URL(path, origin), {
    mode: "no-cors", cache: "no-store", signal: AbortSignal.timeout(1500),
  });
  // The verdicts are the remote check's kinds: which hop failed, said for the line. Codes ride
  // along so the caller never has to read its own words back.
  const diagnose = async () => {
    try { await probe("/"); } catch {
      return { code: "no-content-port", text: `the content port ${contentPort} did not answer (the tunnel may forward only the shell port ` +
        `${shellPort}); run dt remote to forward both ports` };
    }
    try { await probe("/__av/bridge.js"); } catch {
      return { code: "no-bridge", text: `the content port ${contentPort} answered, but av's bridge did not load; a browser ` +
        "extension or the page's policy may be blocking it" };
    }
    return { code: "no-bridge", text: `the content port ${contentPort} answered without a bridge; only an HTML page or an app carries one` };
  };
  return {
    waiting: () => waiting !== 0,
    // Whether a load was waiting for this `ready`; the line goes either way.
    ready() {
      const was = waiting !== 0;
      stop();
      downSeen = false;
      retries = 0;
      unavailable.hidden = true;
      return was;
    },
    load() {
      stop();
      waiting = setTimeout(() => {
        waiting = 0;
        unavailable.textContent = said;
        unavailable.hidden = false;
        const mine = ++load;
        diagnose().then(({ code, text }) => {
          if (load !== mine) return;
          unavailable.textContent = `${said} ${text}`;
          // Only av's own not-answering page proves the app is cold: a bridge-less load the user
          // navigated to (a file, another site) probes the same verdicts and must be left alone.
          // The signal posted during this load, so the wait that reads it consumes it.
          const cold = downSeen;
          downSeen = false;
          if (!cold || code === "no-content-port" || typeof reload !== "function" ||
            !frame.hasAttribute("data-app") || retries >= RETRY_MAX) return;
          retries += 1;
          retry = setTimeout(() => { retry = 0; if (load === mine) reload(); }, RETRY_MS);
        });
      }, READY_WAIT_MS);
    },
    // Av's not-answering page posts this to its parent: the one signal that the app itself is down.
    sawDown(event) {
      if (event.origin === origin && event.source === frame.contentWindow && event.data?.avDown) {
        downSeen = true;
      }
    },
    reset() { stop(); },
  };
}

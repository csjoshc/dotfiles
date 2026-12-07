// The stream's ear on the browser's own word for a lost connection: an open EventSource can sit
// quiet through a dropped network, so 'offline' drops the page's connected marker at once and
// 'online' opens a fresh stream — which the server opens with a snapshot — rather than waiting
// for the old one to error. The browser's parts are stood in for here: location, EventSource and
// window, each in place before the module under test is imported.
let sources;
class FakeSource {
  constructor(url) {
    this.url = url;
    this.handlers = {};
    this.closed = false;
    sources.push(this);
  }
  addEventListener(name, fn) {
    this.handlers[name] = fn;
  }
  close() {
    this.closed = true;
  }
  fire(name, data) {
    this.handlers[name]?.({ data: JSON.stringify(data ?? {}) });
  }
}

let heard, dispatch, ups, listen;
const browser = (name) => heard[name]?.();
const connected = (up) => ups.push(up);

beforeEach(async () => {
  sources = [];
  heard = {};
  dispatch = vi.fn();
  ups = [];
  vi.stubGlobal("location", { pathname: "/p/test" });
  vi.stubGlobal("EventSource", FakeSource);
  vi.stubGlobal("window", {
    addEventListener: (name, fn) => (heard[name] = fn),
    removeEventListener: (name, fn) => {
      if (heard[name] === fn) delete heard[name];
    },
  });
  ({ listen } = await import("../live.js"));
});

afterEach(() => vi.unstubAllGlobals());

describe("the stream hears the browser go offline and back", () => {
  it("offline drops the marker, online opens a fresh stream", () => {
    const close = listen(dispatch, connected);
    expect(sources).toHaveLength(1);
    sources[0].fire("open");
    expect(ups).toEqual([true]);

    browser("offline");
    expect(ups).toEqual([true, false]);

    browser("online");
    expect(sources).toHaveLength(2);
    expect(sources[0].closed).toBe(true);
    sources[1].fire("open");
    expect(ups).toEqual([true, false, true]);
    // The fresh stream's snapshot is dispatched as ever.
    sources[1].fire("snapshot", { version: 1, repos: [], tasks: [], epics: [] });
    expect(dispatch).toHaveBeenCalledTimes(1);
    expect(dispatch.mock.calls[0][0].type).toBe("snapshot");
    close();
  });

  it("the close the caller keeps ends both the stream and the browser's ear", () => {
    const close = listen(dispatch, connected);
    close();
    expect(heard.offline).toBeUndefined();
    expect(heard.online).toBeUndefined();
    expect(sources[0].closed).toBe(true);
  });

  it("ignores malformed JSON in an SSE event without breaking later events", () => {
    const close = listen(dispatch, connected);
    expect(() => sources[0].handlers.task({ data: "{not json" })).not.toThrow();
    expect(dispatch).not.toHaveBeenCalled();

    sources[0].fire("task", { task: { uid: "r1/a" } });
    expect(dispatch).toHaveBeenCalledTimes(1);
    expect(dispatch.mock.calls[0][0].type).toBe("task");
    close();
  });
});

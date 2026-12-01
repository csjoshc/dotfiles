// Validated localStorage reads and writes: storage errors, missing keys and invalid values all
// fall back cleanly without throwing.
import { keep, kept } from "./kept.js";

describe("kept and keep", () => {
  beforeEach(() => localStorage.clear());

  it("returns the fallback when the key is missing, parse throws or parse returns undefined", () => {
    const parse = (raw) => {
      const n = Number(raw);
      return Number.isInteger(n) && n > 0 ? n : undefined;
    };
    expect(kept("missing", parse, 100)).toBe(100);

    localStorage.setItem("bad", "nope");
    expect(kept("bad", parse, 100)).toBe(100);

    localStorage.setItem("throws", "{bad");
    expect(kept("throws", JSON.parse, {})).toEqual({});

    localStorage.setItem("good", "120");
    expect(kept("good", parse, 100)).toBe(120);
  });

  it("swallows storage errors on both read and write, including a throwing localStorage getter", () => {
    const descriptor = Object.getOwnPropertyDescriptor(window, "localStorage");
    Object.defineProperty(window, "localStorage", {
      configurable: true,
      get() {
        throw new DOMException("blocked", "SecurityError");
      },
    });
    try {
      expect(kept("k", (v) => v, "fallback")).toBe("fallback");
      expect(() => keep("k", "value")).not.toThrow();
    } finally {
      Object.defineProperty(window, "localStorage", descriptor);
    }
  });

  it("writes valid values under the key", () => {
    keep("av-test-key", "hello");
    expect(localStorage.getItem("av-test-key")).toBe("hello");
  });
});

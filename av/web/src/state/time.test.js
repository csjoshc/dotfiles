// Shared time constants and compact ISO timestamp formatting.
import { DAY, HOUR, MINUTE, stamp } from "./time.js";

describe("time", () => {
  it("exports consistent millisecond constants", () => {
    expect(MINUTE).toBe(60_000);
    expect(HOUR).toBe(3_600_000);
    expect(DAY).toBe(86_400_000);
  });

  it("formats ISO timestamps to YYYY-MM-DD HH:MM", () => {
    expect(stamp("2026-11-20T19:04:55Z")).toBe("2026-11-20 19:04");
    expect(stamp("2026-11-20T08:00:00+00:00")).toBe("2026-11-20 08:00");
  });
});

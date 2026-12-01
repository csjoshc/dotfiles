// Shared time constants and compact ISO timestamp formatting.

export const MINUTE = 60_000;
export const HOUR = 60 * MINUTE;
export const DAY = 24 * HOUR;

/** `2026-11-20T19:04:55Z` reads `2026-11-20 19:04`. */
export const stamp = (value) => String(value).replace("T", " ").slice(0, 16);

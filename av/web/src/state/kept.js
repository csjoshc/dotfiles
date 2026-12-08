// Validated preferences kept in localStorage. Every read and write swallows storage errors
// (a browser that blocks site data throws when `localStorage` itself is touched, or on get/set),
// so callers never repeat try/catch or trust raw stored strings.

/**
 * Read `key` from localStorage and validate it with `parse(raw)`. Answers `fallback` when the key
 * is absent, storage is unavailable, or `parse` throws or returns `undefined`.
 * @template T
 * @param {string} key
 * @param {(raw: string) => T | undefined} parse
 * @param {T} fallback
 * @returns {T}
 */
export function kept(key, parse, fallback) {
  let raw;
  try {
    raw = localStorage.getItem(key);
  } catch {
    return fallback;
  }
  if (raw === null) return fallback;
  try {
    const parsed = parse(raw);
    return parsed === undefined ? fallback : parsed;
  } catch {
    return fallback;
  }
}

/** Write `value` under `key` in localStorage, ignoring storage errors. */
export function keep(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage unavailable or full: the choice holds for this page alone.
  }
}

/** Remove `key` from localStorage, ignoring storage errors. */
export function drop(key) {
  try {
    localStorage.removeItem(key);
  } catch {
    // Storage unavailable: nothing was kept to remove.
  }
}

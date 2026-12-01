// Shared clipboard copy hooks (`useFlash`, `useCopy`), command copy button (`Copy`), and unified
// one-line path display (`PathText`, middle-cut with copy or head-cut display only).
import { useCallback, useEffect, useRef, useState } from "react";
import { COPIED, COPY } from "./icons.js";

/** How long a copy confirmation stays shown. */
export const COPIED_MS = 1600;

/**
 * Boolean flash that resets to `false` after `ms`, cancelling any pending timer on re-flash,
 * explicit `reset`, or unmount.
 * @param {number} [ms]
 */
export function useFlash(ms = COPIED_MS) {
  const [on, setOn] = useState(false);
  const timer = useRef(0);
  const reset = useCallback(() => {
    clearTimeout(timer.current);
    timer.current = 0;
    setOn(false);
  }, []);
  const flash = useCallback(() => {
    clearTimeout(timer.current);
    setOn(true);
    timer.current = setTimeout(() => {
      timer.current = 0;
      setOn(false);
    }, ms);
  }, [ms]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return { on, flash, reset };
}

/**
 * Clipboard writer with timed "copied" flash and denial status, cleaned up on unmount and reset on
 * re-copy.
 * @param {number} [ms]
 */
export function useCopy(ms = COPIED_MS) {
  const [copied, setCopied] = useState(false);
  const [denied, setDenied] = useState(false);
  const timer = useRef(0);
  const mounted = useRef(true);
  useEffect(
    () => () => {
      mounted.current = false;
      clearTimeout(timer.current);
    },
    [],
  );
  const reset = useCallback(() => {
    clearTimeout(timer.current);
    timer.current = 0;
    setCopied(false);
    setDenied(false);
  }, []);
  const copy = useCallback(
    (text) => {
      if (!navigator.clipboard?.writeText) {
        setCopied(false);
        setDenied(true);
        return Promise.resolve(false);
      }
      return navigator.clipboard.writeText(text).then(
        () => {
          if (!mounted.current) return true;
          clearTimeout(timer.current);
          setDenied(false);
          setCopied(true);
          timer.current = setTimeout(() => {
            timer.current = 0;
            if (mounted.current) setCopied(false);
          }, ms);
          return true;
        },
        () => {
          if (!mounted.current) return false;
          clearTimeout(timer.current);
          setCopied(false);
          setDenied(true);
          return false;
        },
      );
    },
    [ms],
  );
  const said = copied ? "Copied." : denied ? "Could not copy." : "";
  return { copied, denied, said, copy, reset };
}

/**
 * Button that copies a command to the clipboard: briefly shows a check and status word once copied,
 * and shows a status word plus the selectable command when the clipboard write is denied.
 * @param {{id?: string, command: string}} props
 */
export function Copy({ id, command }) {
  const { copied, denied, said, copy } = useCopy();
  return (
    <>
      <button
        type="button"
        id={id}
        className="av-button attention-copy"
        aria-label={`Copy command: ${command}`}
        data-copied={copied || undefined}
        onClick={() => copy(command)}
      >
        <svg className="attention-icon" viewBox="0 0 16 16" aria-hidden="true">
          <path d={copied ? COPIED : COPY} />
        </svg>
      </button>
      {said && (
        <span className="attention-copy-said" role="status">
          {denied ? `${said} It stays here to select:` : said}
        </span>
      )}
      {denied && <code className="attention-command">{command}</code>}
    </>
  );
}

/**
 * A path on one line: `cut="middle"` keeps the start and last two segments (default); `cut="head"`
 * lets the leading directory yield to an ellipsis while keeping the filename. When `copy` is true
 * (default), pressing copies the path to the clipboard.
 * @param {{path: string, id?: string, cut?: "middle" | "head", copy?: boolean, className?: string}} props
 */
export function PathText({ path, id, cut = "middle", copy = true, className = "path-text" }) {
  const { copied, copy: write } = useCopy();
  const split =
    cut === "head"
      ? path.lastIndexOf("/") + 1
      : (() => {
          const names = path.split("/");
          return names.length > 3 ? names.slice(0, -2).join("/").length : 0;
        })();
  const parts = (
    <>
      <span className={`${className}-head`}>{path.slice(0, split)}</span>
      <span className={`${className}-tail`}>{path.slice(split)}</span>
    </>
  );
  if (!copy) {
    return (
      <span id={id} className={className} title={path}>
        {parts}
      </span>
    );
  }
  return (
    <button
      type="button"
      id={id}
      className={className}
      title={`${path}\nPress to copy`}
      aria-label={`${path}: copy`}
      onClick={() => write(path)}
    >
      {copied ? <span className={`${className}-tail`}>Copied</span> : parts}
    </button>
  );
}

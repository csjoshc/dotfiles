// The menu by a passage of the note: the three calls the owner makes on words of it. A selection in
// the note opens it under the selection's end; from the keyboard the note's region holds a place,
// one block of the note, and Enter opens it under that block. Nothing here is put inside the note:
// the region itself is given a tab stop and a label, and the menu and the place's outline stand in
// this view's own region, in the page's coordinates. A reader's software is told the first words of
// the block the keys move the place to.
import "./Menu.css";

import { Toolbar } from "@base-ui/react/toolbar";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { cutPassage, linesOf, shownText } from "../../../client/capture.js";
import * as turn from "../../../client/riddle/turn.js";
import * as words from "../../../client/riddle/words.js";
import { blocks, note } from "./blocks.js";
import { FIELD, focusField, openThread, openThoughtFor, usePage, useRiddle } from "./page.jsx";

const CALLS = ["challenge", "ask", "draw"];
// What the note's region is called while this view gives it a tab stop.
const LABEL = "The note. Arrow keys move between passages; Enter opens the calls for one.";
// What the note holds that is never text the page shows, as the shell names it for its own capture.
const NEVER_SHOWN = "script, style, noscript, template";
// A touch selection ends with no mouse release: it is taken once it has not changed for this long.
const SETTLED = 300;
// Pixels: the menu's distance from the window's sides and from its passage, and the outline's from its block.
const EDGE = 8;
const GAP = 6;
const PAD = 4;
// What ends a press of the mouse in the page: its release, or the event that comes in place of one.
const ENDS = ["mouseup", "contextmenu", "dragend"];
// The keys the toolbar takes: none of them goes on to the page's or the shell's listeners.
const USED = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Enter", " "]);
// The keys that pick a block's words, one at a time.
const ARROWS = new Set(["ArrowLeft", "ArrowRight"]);
// The most characters of a block that are said when the place moves to it, and what is said before any move.
const SAID = 80;
const SILENT = { count: 0, words: "" };

const within = (at, count) => Math.max(0, Math.min(at, count - 1));

// The selection's range as far as it is in the note, or null: nothing is selected, or the selection
// began outside the note. A triple-click on the note's last block ends its range past the note.
function chosen(region) {
  const selection = getSelection();
  if (!selection?.rangeCount || selection.isCollapsed || !region.contains(selection.anchorNode)) return null;
  const range = selection.getRangeAt(0).cloneRange();
  if (!region.contains(range.startContainer)) range.setStart(region, 0);
  if (!region.contains(range.endContainer)) range.setEnd(region, region.childNodes.length);
  return range;
}

// A text with no half of a character at either end. A string holds an emoji as a pair of units, and
// the shell cuts the text around a passage by units: a cut inside a pair leaves one half, which av
// cannot write, and it refuses the whole turn of a call that holds one.
const whole = (text) => text.replace(/^[\uDC00-\uDFFF]/, "").replace(/[\uD800-\uDBFF]$/, "");

// The passage a range of the note covers, as a call carries it, or null when it shows no words.
function passageOf(region, range, caps) {
  const { text, start, end } = shownText(region, NEVER_SHOWN, range);
  // Nothing of the passage is cut here: one over the cap is refused whole, not sent short.
  const cut = cutPassage(text, start, end, { ...caps, selection: Infinity });
  const quote = whole(cut.exact);
  if (!quote.trim()) return null;
  return { kind: "passage", quote, prefix: whole(cut.prefix), suffix: whole(cut.suffix), lines: linesOf(region, range) };
}

// Whether what the bar is on is the whole note, where a text is about nothing yet, or this passage.
function isAbout(target, passage) {
  return target.kind === "note" || (target.kind === "passage" && ["quote", "prefix", "suffix", "lines"].every((part) => target[part] === passage[part]));
}

// The range over the whole of a block.
function rangeOf(block) {
  const range = document.createRange();
  range.selectNodeContents(block);
  return range;
}

// The words of a block as ranges, in reading order: each run of text that is not blank. A block over
// the selection cap is picked a word at a time with these, so one word is a passage the calls take.
function wordsOf(block) {
  const found = [];
  const walk = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const text = walk.currentNode;
    for (const match of text.data.matchAll(/\S+/g)) {
      const range = document.createRange();
      range.setStart(text, match.index);
      range.setEnd(text, match.index + match[0].length);
      found.push(range);
    }
  }
  return found;
}

// The range over the words from `pick`'s anchor to its focus, the two in either order.
function pickedRange(words, pick) {
  if (!pick || !words.length) return null;
  const lo = words[Math.min(pick.anchor, pick.focus)];
  const hi = words[Math.max(pick.anchor, pick.focus)];
  if (!lo || !hi) return null;
  const range = document.createRange();
  range.setStart(lo.startContainer, lo.startOffset);
  range.setEnd(hi.endContainer, hi.endOffset);
  return range;
}

// The words of the block at `at`, made once and kept in `cache` until the note is drawn again.
function wordsAt(cache, at) {
  if (!cache.has(at)) cache.set(at, wordsOf(blocks()[at]));
  return cache.get(at);
}

// A key of the note's own is the region's when no command key is held: Shift only lengthens a pick.
function takes(event, region) {
  return event.target === region && !event.metaKey && !event.ctrlKey && !event.altKey;
}

// Whether the keys in the note take this one: a visit is under way (Enter begins one), and Shift
// only lengthens a pick of words.
function spare(event, walking) {
  if (!walking && event.key !== "Enter") return false;
  return !event.shiftKey || ARROWS.has(event.key);
}

// Moves the pick of words by one: the first press puts it on a word, and each after moves or,
// with Shift, lengthens it from where it began. The words picked are said for a reader.
function pickWord(pick, key, extending, wordList, setPick, setSaid) {
  const forward = key === "ArrowRight";
  const step = pick ? within(pick.focus + (forward ? 1 : -1), wordList.length) : forward ? 0 : wordList.length - 1;
  const next = { anchor: pick && extending ? pick.anchor : step, focus: step };
  setPick(next);
  const range = pickedRange(wordList, next);
  range?.startContainer.parentElement?.scrollIntoView?.({ block: "nearest" });
  setSaid((was) => ({ count: was.count + 1, words: firstWords(range?.toString() ?? "") }));
}

// The range the menu is opened on: a selection's or a pick's own, or the whole block the keys are at.
function spot(keys, picked, range) {
  if (!keys) return range;
  return picked ? range : null;
}

// Whether the menu that is open is a selection's, which goes with the selection: one the keys
// opened stays.
function closable(open) {
  return Boolean(open?.range) && !open?.keys;
}

// The box the place's outline stands around: the words picked, or the whole block.
function placeBox(block, pick, wordsFor) {
  if (!pick) return block;
  return pickedRange(wordsFor(), pick)?.getBoundingClientRect() ?? block;
}

// A kept payload that names another note: it is not attached to this note's words, and the owner
// says whether to rebind it here. A payload with no name is an older one, and is this note's.
function Moved({ storage, note: here }) {
  const [from, setFrom] = useState(null);
  useEffect(() => {
    if (!storage) return;
    let held = null;
    try {
      held = JSON.parse(storage.getItem(here) ?? "null");
    } catch {
      return; // what cannot be read is not attached either, and nothing is asked
    }
    if (held === null || typeof held !== "object") return;
    if (typeof held.note !== "string") {
      try {
        storage.setItem(here, JSON.stringify({ ...held, note: here }));
      } catch {
        // A storage that refuses keeps nothing; the page works on without it.
      }
      return;
    }
    if (held.note !== here) setFrom(held.note);
  }, [storage, here]);
  if (from === null) return null;
  // Attaches the kept payload to this note, or lets it go: what the page read at its start stays
  // until it is loaded again, so this says what the next one will find.
  const keep = () => {
    try {
      const held = JSON.parse(storage?.getItem(here) ?? "null") ?? {};
      storage?.setItem(here, JSON.stringify({ ...held, note: here }));
    } catch {
      // As above.
    }
    setFrom(null);
  };
  const drop = () => {
    try {
      storage?.removeItem(here);
    } catch {
      // As above.
    }
    setFrom(null);
  };
  return (
    <div role="alertdialog" aria-label="Drafts from another note" className="rd-menu" style={{ display: "block", maxWidth: "min(28rem, calc(100vw - 1rem))" }}>
      <p className="av-status" style={{ margin: "0 0 0.5rem" }}>These drafts were kept for another note. Rebind them here?</p>
      <div style={{ display: "flex", gap: "0.375rem" }}>
        <button type="button" className="av-button" onClick={keep}>Rebind</button>
        <button type="button" className="av-button" onClick={drop}>Start fresh</button>
      </div>
    </div>
  );
}

// The first words of a text, on one line. Counted in characters, so half of an emoji is never said.
function firstWords(text) {
  const line = text.trim().split(/\s+/).join(" ");
  const characters = [...line];
  return characters.length > SAID ? `${characters.slice(0, SAID).join("")}…` : line;
}

// The last line of text a range covers, in the window's coordinates.
function endOf(range) {
  return [...range.getClientRects()].filter((rect) => rect.width && rect.height).at(-1) ?? range.getBoundingClientRect();
}

// Files one draft of `text` on `target` under `name`'s call, and empties the field of what it
// took: answers whether the draft was filed (a refusal is said in the status and is no filing).
function fileDraft({ store, limits, name, text, target, mine, clearOver }) {
  const field = document.getElementById(FIELD);
  const draft = turn.draftOf(turn.newId(crypto.getRandomValues(new Uint8Array(12))), name, text, target);
  const refused = turn.fits(draft, limits);
  if (refused) {
    store.send({ type: "say", status: refused });
    return false;
  }
  // The sentence was about the text before this one.
  if (clearOver && mine && store.get().status === words.textOver(limits.text)) store.send({ type: "say", status: "" });
  store.send({ type: "draft", draft, limit: limits.requests });
  // A turn that is full takes no draft and says so: what was typed (or the call's own words) stays.
  if (text && store.get().drafts.some((one) => one.id === draft.id)) {
    field.value = "";
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }
  return true;
}

// SPIKE (Thread A): Riddle this on a passage with an open thought joins that thread as a reply
// draft, instead of filing a second card. Answers whether the call was handled here.
function joinChallenge({ store, limits, passage, joined, close }) {
  const field = document.getElementById(FIELD);
  // What is typed is this call's while the bar is on the whole note or on these same words.
  const mine = isAbout(store.get().target, passage);
  const typed = mine ? (field?.value ?? "") : "";
  const filed = fileDraft({ store, limits, name: "reply", text: typed || "Riddle this", target: { kind: "thought", id: joined.id }, mine, clearOver: false });
  if (!filed) return true;
  close();
  getSelection()?.removeAllRanges();
  openThread(joined.id, false);
  return true;
}

// SPIKE (Thread A): Ask / Riddle this on a passage with an open thought joins that thread
// instead of filing a second card. Draw still asks for a sketch of the passage, so it never joins.
function joinOpenThought({ name, passage, store, limits, close }) {
  const joined = name === "draw" ? null : openThoughtFor(store.get().thoughts, passage.quote);
  if (!joined) return false;
  if (name === "ask") {
    store.send({ type: "target", target: { kind: "thought", id: joined.id } });
    close();
    getSelection()?.removeAllRanges();
    openThread(joined.id, true);
    return true;
  }
  return name === "challenge" ? joinChallenge({ store, limits, passage, joined, close }) : false;
}

export function Menu() {
  const { store, limits, key, storage } = usePage();
  const { drawn } = useRiddle();
  // The menu that is open: {passage, range}. `range` is the selection it was opened for, or null
  // when the keys opened it for the block at the place.
  const [open, setOpen] = useState(null);
  // The block the keys are at, by its number: the shell replaces the blocks on every change.
  const [place, setPlace] = useState(0);
  // The words the keys picked in that block, {anchor, focus}, by their number in it; null while none.
  // A block over the selection cap is picked this way, one word at a time.
  const [pick, setPick] = useState(null);
  // The words of each block, made once a drawing of the note: a long block is read once, not at each key.
  const wordCache = useRef(new Map());
  // Whether the keys are in use in the note, so the place is shown.
  const [walking, setWalking] = useState(false);
  // Counts the times the note was laid out again, so what stands by its text is placed again.
  const [moved, setMoved] = useState(0);
  // What a reader's software is told of the place: the first words of the block the keys moved it
  // to. Counted, so that the same words are said again at the next move.
  const [said, setSaid] = useState(SILENT);
  const menu = useRef(null);
  const outline = useRef(null);
  const timer = useRef(0);
  const caps = limits.args.riddle;
  const byKeys = Boolean(open?.keys);

  // Closes the menu. Focus that was in it goes back to the note's region, where the keys go on:
  // they took it into the menu, whatever the browser makes of a focus a script set.
  const close = () => {
    clearTimeout(timer.current);
    if (menu.current?.contains(document.activeElement)) {
      note()?.focus();
      setWalking(true);
    }
    setOpen(null);
  };

  // The keys' visit to the note ends. What was said was for that visit: the next one hears nothing
  // until the place moves.
  const leave = () => {
    setWalking(false);
    setPick(null);
    setSaid(SILENT);
  };

  // Opens the menu for a range of the note, or says that its passage is too long. `keys` is whether
  // the keys opened it; `picked` is a range of words they picked, which it stands by, not the block.
  const offer = (region, range, keys, picked = false) => {
    const passage = passageOf(region, range, caps);
    if (!passage) return;
    const over = words.quoteOver(caps.selection);
    if ([...passage.quote].length > caps.selection) {
      setOpen(null);
      store.send({ type: "say", status: over });
      return;
    }
    // The sentence was about the passage before this one.
    if (store.get().status === over) store.send({ type: "say", status: "" });
    setOpen({ passage, range: spot(keys, picked, range), keys });
  };

  // The region is the note's own element, which stays: a tab stop and a name, taken off again.
  useEffect(() => {
    const region = note();
    if (!region) return undefined;
    region.setAttribute("tabindex", "0");
    region.setAttribute("aria-label", LABEL);
    const moves = () => setMoved((count) => count + 1);
    const watch = new ResizeObserver(moves);
    watch.observe(region);
    window.addEventListener("resize", moves);
    return () => {
      region.removeAttribute("tabindex");
      region.removeAttribute("aria-label");
      watch.disconnect();
      window.removeEventListener("resize", moves);
    };
  }, []);

  // The note was drawn again: the place is one of the blocks it has now, and a menu that was open
  // was for words that may be gone. The words kept are of the blocks as they were.
  useEffect(() => {
    wordCache.current.clear();
    setPick(null);
    setPlace((at) => within(at, blocks().length));
    close();
  }, [drawn]);

  // A selection, by the mouse or a touch.
  useEffect(() => {
    const region = note();
    if (!region) return undefined;
    let held = false;
    // A press that began on the menu is under way. A touch screen may drop the selection at a tap
    // outside it before the tap's click is sent, and a menu that went with it would never be pressed.
    let pressing = false;
    // The menu of a selection goes with it; one the keys opened is not the selection's to close.
    const drop = () => setOpen((was) => (closable(was) ? null : was));
    const read = () => {
      const range = chosen(region);
      if (range) offer(region, range, false);
      else drop();
    };
    // While a button is held the selection is still being made: the release opens the menu.
    const settled = () => (held ? soon(settled, SETTLED) : read());
    const soon = (run, wait) => {
      clearTimeout(timer.current);
      timer.current = setTimeout(run, wait);
    };
    const down = (event) => {
      // The main button is the one a selection is made with.
      if (event.button === 0) held = true;
      if (menu.current?.contains(event.target)) return;
      setOpen(null);
      // The mouse is in use now, and the note may keep the focus the keys gave it: the keys are the page's again.
      leave();
      // The place follows a press in the note, so the keys go on from where the owner reads.
      const at = blocks().findLastIndex((block) => block.contains(event.target));
      if (at >= 0) setPlace(at);
    };
    const up = () => {
      held = false;
    };
    // After the release's own effect: a click on selected words drops the selection just after it.
    const released = () => soon(read, 0);
    const changed = () => {
      if (!getSelection()?.isCollapsed) {
        soon(settled, SETTLED);
      } else {
        clearTimeout(timer.current);
        if (!pressing) drop();
      }
    };
    // The press on the menu is over: its click was sent, it was cancelled (the finger scrolled the
    // page), or another press began elsewhere. A menu whose selection went meanwhile goes now.
    const pressOver = () => {
      if (pressing && getSelection()?.isCollapsed) drop();
      pressing = false;
    };
    const pressed = (event) => {
      if (menu.current?.contains(event.target)) pressing = true;
      else pressOver();
    };
    const escaped = (event) => {
      if (event.key === "Escape") close();
    };
    document.addEventListener("mousedown", down);
    // A press ends in a release, or in what takes the release from the page: the context menu, a
    // drag of what is selected, another window. Held for ever, it would keep every later selection waiting.
    for (const end of ENDS) document.addEventListener(end, up, true);
    window.addEventListener("blur", up);
    region.addEventListener("mouseup", released);
    document.addEventListener("selectionchange", changed);
    document.addEventListener("pointerdown", pressed);
    document.addEventListener("pointercancel", pressOver);
    // The document hears a click after the menu did, so the call it pressed is made first.
    document.addEventListener("click", pressOver);
    document.addEventListener("keydown", escaped);
    return () => {
      clearTimeout(timer.current);
      document.removeEventListener("mousedown", down);
      for (const end of ENDS) document.removeEventListener(end, up, true);
      window.removeEventListener("blur", up);
      region.removeEventListener("mouseup", released);
      document.removeEventListener("selectionchange", changed);
      document.removeEventListener("pointerdown", pressed);
      document.removeEventListener("pointercancel", pressOver);
      document.removeEventListener("click", pressOver);
      document.removeEventListener("keydown", escaped);
    };
  }, []);

  // The keys, while the region itself has focus: a link inside it keeps its own.
  useEffect(() => {
    const region = note();
    if (!region) return undefined;
    const keyed = (event) => {
      if (!takes(event, region)) return;
      // Shift is held only to lengthen a pick of words; every other key with it is the page's.
      const extending = event.shiftKey;
      // Outside a visit of the keys (the mouse put the focus here, or was pressed since) Space, the
      // arrows, Home and End are the page's and scroll it, as in any document. Enter does nothing
      // there, so it begins a visit at the block that was pressed.
      if (!spare(event, walking)) return;
      const all = blocks();
      const to = { ArrowDown: place + 1, ArrowUp: place - 1, Home: 0, End: all.length - 1 };
      // Words are picked in the block at the place, so a block too long for one passage is still called on.
      const wordList = ARROWS.has(event.key) ? wordsAt(wordCache.current, place) : [];
      if (Object.hasOwn(to, event.key)) {
        event.preventDefault();
        const at = within(to[event.key], all.length);
        setPlace(at);
        setPick(null);
        setWalking(true);
        all[at]?.scrollIntoView({ block: "nearest" });
        // Once a move: a key that leaves the place where it is says nothing again.
        if (at !== place && all[at]) {
          const { text, start, end } = shownText(region, NEVER_SHOWN, rangeOf(all[at]));
          setSaid((was) => ({ count: was.count + 1, words: firstWords(text.slice(start, end)) }));
        }
      } else if (wordList.length) {
        event.preventDefault();
        setWalking(true);
        pickWord(pick, event.key, extending, wordList, setPick, setSaid);
      } else if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        setWalking(true);
        // A menu a selection opened is the one the owner means: the keys go into it.
        if (open?.range) {
          menu.current?.querySelector("button")?.focus();
        } else if (pick) {
          offer(region, pickedRange(wordsAt(wordCache.current, place), pick), true, true);
        } else if (all[place]) {
          offer(region, rangeOf(all[place]), true);
        }
      }
    };
    // A browser says of a focus whether the keys made it: one a press of the mouse made begins no visit.
    const focused = () => setWalking(region.matches(":focus-visible"));
    region.addEventListener("keydown", keyed);
    region.addEventListener("focus", focused);
    region.addEventListener("blur", leave);
    return () => {
      region.removeEventListener("keydown", keyed);
      region.removeEventListener("focus", focused);
      region.removeEventListener("blur", leave);
    };
  });

  const shown = walking || byKeys;

  // Where the two boxes stand is read from the page once they are drawn: the menu's size is not
  // known before. Its width is kept inside the window's, and it stands under its passage's end, or
  // above the passage where under it there is no room.
  useLayoutEffect(() => {
    // The pick of words stands in the outline where it is, over the block's own place.
    const block = placeBox(blocks()[place]?.getBoundingClientRect(), pick, () => wordsAt(wordCache.current, place));
    // A note with no block has no place to show.
    if (outline.current) outline.current.hidden = !block;
    if (outline.current && block) {
      Object.assign(outline.current.style, {
        left: `${block.left + scrollX - PAD}px`, top: `${block.top + scrollY - PAD}px`,
        width: `${block.width + 2 * PAD}px`, height: `${block.height + 2 * PAD}px`,
      });
    }
    const by = open?.range ? endOf(open.range) : block;
    if (!menu.current || !by) return;
    const page = document.documentElement;
    const { offsetWidth: width, offsetHeight: height } = menu.current;
    const left = Math.max(EDGE, Math.min(open.range ? by.right : by.left, page.clientWidth - width - EDGE));
    // The bar is fixed over the window's bottom, as high as the root's --rd-bar says: a menu that
    // would reach under the bar's top edge stands above its passage, when that is inside the window.
    const floor = page.clientHeight - (Number.parseFloat(getComputedStyle(page).getPropertyValue("--rd-bar")) || 0);
    const above = (open.range?.getBoundingClientRect() ?? by).top - GAP - height;
    const top = by.bottom + GAP + height > floor && above >= 0 ? above : by.bottom + GAP;
    Object.assign(menu.current.style, { left: `${left + scrollX}px`, top: `${top + scrollY}px` });
  }, [open, place, pick, shown, drawn, moved]);

  // Opened from the keys, the menu takes focus; opened by the mouse it leaves focus, and so the
  // selection, where they are. Not in the turn that draws it: the toolbar numbers its buttons just
  // after, and a button focused before it has its number leaves the toolbar with no tab stop.
  useEffect(() => {
    if (!byKeys) return undefined;
    const later = setTimeout(() => menu.current?.querySelector("button")?.focus(), 0);
    return () => clearTimeout(later);
  }, [open]);

  const call = (name) => {
    const { passage } = open;
    if (joinOpenThought({ name, passage, store, limits, close })) return;
    if (name === "ask") {
      store.send({ type: "target", target: passage });
    } else {
      const field = document.getElementById(FIELD);
      // What is typed is this call's while the bar is on the whole note or on these same words. A
      // reply being typed in a thought, or a question on other words, stays where it is, and the
      // call goes with its own words.
      const mine = isAbout(store.get().target, passage);
      const typed = mine ? (field?.value ?? "") : "";
      if (!fileDraft({ store, limits, name, text: typed, target: passage, mine, clearOver: true })) return;
    }
    close();
    getSelection()?.removeAllRanges();
    if (name === "ask") focusField();
  };

  const keyed = (event) => {
    if (event.key === "Escape") close();
    if (event.key === "Escape" || USED.has(event.key)) event.stopPropagation();
  };

  return (
    <>
      {/* A kept payload of another note is not attached: the owner says if it is this note's after all. */}
      <Moved storage={storage} note={key} />
      {shown && <div ref={outline} className="rd-place" />}
      {/* There while the place is shown, so before it moves. New words are a new element, so the same words said twice are read twice. */}
      {shown && <p className="rd-said" aria-live="polite"><span key={said.count}>{said.words}</span></p>}
      {open && (
        <Toolbar.Root
          ref={menu}
          className="rd-menu"
          aria-label={words.targetOf(open.passage, [])}
          onKeyDown={keyed}
          // A press on the menu takes neither focus nor the selection from the note.
          onMouseDown={(event) => event.preventDefault()}
        >
          {CALLS.map((name) => (
            <Toolbar.Button key={name} className="av-button rd-call" onClick={() => call(name)}>
              {turn.LABELS[name]}
            </Toolbar.Button>
          ))}
        </Toolbar.Root>
      )}
    </>
  );
}

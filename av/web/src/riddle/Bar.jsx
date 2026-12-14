// The one place on a riddle note's page where the owner types and sends: what the next message is
// about, one field, the drafts that wait, and Send. Every other view points the bar at something or
// hands it a draft through the store, and reads or empties the field through the DOM. No other
// view posts a turn. The bar is always in view, so it also tells of the thoughts riddle answered
// outside the window, and it offers the owner's way out of a thoughts file the page cannot read
// (Recovery): the file as a download, or a fresh one with the old kept as a backup.
import "./Bar.css";

import { useCallback, useEffect, useLayoutEffect, useRef } from "react";

import { keep, kept, watch } from "../../../client/riddle/drafts.js";
import * as turn from "../../../client/riddle/turn.js";
import * as words from "../../../client/riddle/words.js";
import { typing } from "../components/focus.js";
import { FIELD, openThread, openThoughtFor, showPassage, usePage, useRiddle } from "./page.jsx";

// av's words for the bar's own controls, which words.js does not hold.
const MESSAGE = "Message";
const ADD = "Add";
const ADD_SAYS = "Add to drafts: keep this message, and Send sends every draft at once";
// The field with nothing typed, naming what a message is about, and the words of the chip that
// says the same: it reads as a choice the owner makes, though it is made in the note or on a card
// and not in the bar.
const PLACEHOLDER = "Ask about the note, or select a passage first";
const PLACEHOLDER_PASSAGE = "Ask about the passage";
// A reply's field names the thought the way the chip does.
const PLACEHOLDER_THOUGHT = (id) => `Reply to thought ${id}`;
const CHIP_SAYS = "What your message is about. Select words in the note, or press Reply on a card, to change it.";
const DRAFTS = "Drafts";
const WHOLE_NOTE = "Back to the whole note";
const REMOVE = "Remove draft";
const GONE = "its thought is gone";
const SHOW = "Show";

// The region the server sends for the bar, and the id of the words that say what a message is about.
const REGION = "rd-bar";
const ABOUT = "rd-bar-about";
// The id of the button that shows a new thought: the words beside it are its label, so a press on
// them is one on the button.
const SHOWS = "rd-bar-show";
// What keeps a typed text in the field when a draft would be made of it: av would refuse the text,
// or the turn has no room for one more draft.
const REFUSED = "refused";
const FULL = "full";
// How long the field's text is still before it is kept: a write a pause, not a write a key.
const PAUSE = 250;
// The most characters of a draft's text its row shows.
const SHOWN = 60;

// The field as tall as its text. The stylesheet stops it at about five lines, and it scrolls from there.
function fit(field) {
  field.style.height = "auto";
  // Empty, it keeps the one row it is given, whatever its look becomes.
  if (!field.value) return;
  const style = getComputedStyle(field);
  const border = parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
  const padding = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
  // What scrolls counts the padding and not the border; a height counts them by the box's sizing.
  field.style.height = `${field.scrollHeight + (style.boxSizing === "border-box" ? border : -padding)}px`;
}

// Emptied as any view empties it, so what follows the field's text hears of it once, in one place.
function empty(field) {
  field.value = "";
  field.dispatchEvent(new Event("input", { bubbles: true }));
}

// The first words of a text, on one line. Counted in characters, so half of an emoji is never shown.
function firstWords(text) {
  const line = text.trim().split(/\s+/).join(" ");
  const characters = [...line];
  if (characters.length <= SHOWN) return line;
  const cut = characters.slice(0, SHOWN).join("");
  const end = cut.lastIndexOf(" ");
  return `${end > 0 ? cut.slice(0, end) : cut}…`;
}

// What a draft's row says after its call. A call made with nothing typed has its label for a text,
// so the row names what it is on instead: two of them on two passages are told apart.
function saidOf(draft, thoughts) {
  if (draft.text !== turn.LABELS[draft.call]) return firstWords(draft.text);
  if (draft.call === "reply") return words.targetOf({ kind: "thought", id: draft.thought }, thoughts);
  return words.targetOf(draft.call === "chat" ? { kind: "note" } : { kind: "passage", quote: draft.quote }, thoughts);
}

// The drafts a refused turn's one sentence is about: a reply it names by its thought. A number is
// matched whole, so thought 1 is not blamed for 11.
function blamedFor(drafts, said) {
  return drafts.filter((draft) => draft.call === "reply" && new RegExp(`no thought ${draft.thought}(?!\\d)`).test(said));
}

// What a refused turn says, and the rows it is about: the server's sentence alone when it names none.
function refusalOf(drafts, said, thoughts) {
  const about = blamedFor(drafts, said);
  if (!about.length) return { said, blamed: [] };
  return { said: `${about.map((draft) => saidOf(draft, thoughts)).join(", ")}: ${said}`, blamed: about.map((draft) => draft.id) };
}

// Sets a refused thoughts file aside and takes the fresh one the route answers. The page's drafts
// and field are its own, and stay; a refusal is said in the status.
async function startFresh(api, store) {
  const { gen, setup } = store.get();
  const answer = await api.startFresh();
  if (!answer.ok) {
    store.send({ type: "say", status: answer.said ?? words.unanswered() });
    return;
  }
  // Through the gen-guarded `loaded`, not the live `thoughts`: a live event counted since the
  // request began is newer than this answer, and its thoughts stay.
  store.send({ type: "loaded", gen: answer.gen ?? gen, setup, thoughts: answer.thoughts, rev: answer.rev });
  store.send({ type: "say", status: words.startedFresh(answer.backup) });
}

// The owner's way out of a thoughts file the page cannot read, drawn only for one it can name.
function Recovery({ api, store, said }) {
  if (!said) return null;
  return (
    <div className="rd-bar-line rd-bar-recover">
      <span>{said}</span>
      <a className="av-button rd-bar-small" href={api.thoughtsFileUrl()} download>
        {words.DOWNLOAD}
      </a>
      <button type="button" className="av-button rd-bar-small" onClick={() => startFresh(api, store)}>
        {words.START_FRESH}
      </button>
    </div>
  );
}

function Draft({ draft, thoughts, onRemove }) {
  const said = `rd-draft-${draft.id}`;
  return (
    <li className="rd-bar-draft" data-gone={draft.gone ? "" : undefined}>
      <span id={said} className="rd-bar-said">
        <span className="rd-bar-call">{turn.LABELS[draft.call]}</span>{" "}
        <span className="rd-bar-text">{saidOf(draft, thoughts)}</span>
      </span>
      {draft.gone && <span className="rd-bar-gone">{GONE}</span>}
      {draft.refused && <span className="rd-bar-refused">{draft.refused}</span>}
      <button type="button" className="av-button rd-bar-small" aria-label={REMOVE} aria-describedby={said} onClick={onRemove}>
        ×
      </button>
    </li>
  );
}

/**
 * The drafts, the field's text and what the bar is on as they are now, kept under `key`. Read from
 * the store and the field when it runs, so a write that was put off keeps what is there then. A
 * change another tab kept (`theirs`) is not written back: two tabs would keep each other's copy for
 * as long as each wrote its own field's text over it.
 */
function rememberNow(store, storage, key, field, theirs) {
  if (theirs.current) {
    theirs.current = false;
    return;
  }
  const { drafts, target } = store.get();
  if (field.current) keep(storage, key, drafts, field.current.value, target);
}

/**
 * A draft or the bar's target another tab kept: this page draws it too, without a reload, and does
 * not keep it back (`theirs`), or two tabs would write each other's copy for as long as they ran.
 */
function useSharedDrafts(store, storage, key, limits, field, theirs) {
  useEffect(
    () =>
      watch(key, () => {
        if (!storage) return; // site data blocked: this tab keeps nothing, and reads nothing
        const held = kept(storage, key, limits);
        const before = store.get();
        store.send({ type: "drafts", drafts: held.drafts, target: held.target, limits, exact: true });
        theirs.current = store.get() !== before;
        // The field's text is the other tab's now too. Set as it is, with no input event: the
        // listener that keeps a typed text would write it straight back.
        if (field.current && field.current.value !== held.text) {
          field.current.value = held.text;
          fit(field.current);
        }
      }),
    [store, storage, key, limits, field, theirs],
  );
}

export function Bar() {
  const { store, api, limits, storage, key, keptText } = usePage();
  const state = useRiddle();
  const field = useRef(null);
  const cameFrom = useRef(null); // what had the keyboard when `/` took it to the field
  const theirs = useRef(false); // the store's next change is what another tab kept, not this one

  // The drafts, the field's text and what the bar is on as they are now, kept for a reload.
  const remember = useCallback(() => rememberNow(store, storage, key, field, theirs), [store, storage, key]);

  useSharedDrafts(store, storage, key, limits, field, theirs);

  // A change of the drafts or of what the bar is on is kept at once; the field's text, below, a
  // moment after the last key.
  useEffect(() => {
    remember();
  }, [remember, state.drafts, state.target]);

  // What follows the field's text: its height and the kept copy. The listener is the DOM's own,
  // since another view empties the field and says so by an `input` event.
  useLayoutEffect(() => {
    const typedIn = field.current;
    const refit = () => fit(typedIn);
    let waiting = 0;
    const typed = () => {
      refit();
      clearTimeout(waiting);
      waiting = setTimeout(remember, PAUSE);
    };
    refit();
    typedIn.addEventListener("input", typed);
    // A window of another width wraps the text anew.
    window.addEventListener("resize", refit);
    // A reload inside the pause still keeps the last words typed.
    window.addEventListener("pagehide", remember);
    return () => {
      clearTimeout(waiting);
      typedIn.removeEventListener("input", typed);
      window.removeEventListener("resize", refit);
      window.removeEventListener("pagehide", remember);
    };
  }, [remember]);

  // Nothing stands under the bar: the layout pads the note and the margin by the bar's height, and
  // a control that takes focus by Tab is scrolled clear of it.
  useLayoutEffect(() => {
    const region = document.getElementById(REGION);
    const root = document.documentElement;
    if (!region) return undefined;
    const measure = () => {
      const height = `${region.getBoundingClientRect().height}px`;
      root.style.setProperty("--rd-bar", height);
      root.style.scrollPaddingBottom = height;
    };
    measure();
    const watched = new ResizeObserver(measure);
    watched.observe(region);
    return () => {
      watched.disconnect();
      root.style.removeProperty("--rd-bar");
      root.style.scrollPaddingBottom = "";
    };
  }, []);

  // `/` anywhere on the page goes to the field, but where it is a character being typed.
  useEffect(() => {
    const slash = (event) => {
      if (event.key !== "/" || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (typing(event.target)) return;
      // Prevented, or the key would be typed into the field it just reached.
      event.preventDefault();
      // Where the keyboard was, so Esc in the field can give it back.
      cameFrom.current = document.activeElement;
      field.current?.focus();
    };
    document.addEventListener("keydown", slash);
    return () => document.removeEventListener("keydown", slash);
  }, []);

  // Makes a draft of what the field holds, on what the bar points at, and answers what kept the
  // text in the field: REFUSED or FULL, each with its reason said, or "" when nothing did. The
  // draft was then taken and the field is empty, or there was nothing to make a draft of.
  const add = () => {
    const typed = field.current.value;
    if (!typed.trim()) return "";
    const { target: wanted, thoughts } = store.get();
    // SPIKE (Thread A): a message on a passage that already has an open thought joins that
    // thread as a reply, instead of filing a second card on the same words.
    const joined = wanted.kind === "passage" ? openThoughtFor(thoughts, wanted.quote) : null;
    const target = joined ? { kind: "thought", id: joined.id } : wanted;
    if (joined) {
      store.send({ type: "target", target });
      openThread(joined.id, false);
    }
    const id = turn.newId(crypto.getRandomValues(new Uint8Array(12)));
    const draft = turn.draftOf(id, turn.callFor(target), typed, target);
    if (!draft) return "";
    const refused = turn.fits(draft, limits);
    if (refused) {
      store.send({ type: "say", status: refused });
      return REFUSED;
    }
    store.send({ type: "draft", draft, limit: limits.requests });
    // A turn that is full takes no more and says so: the text stays, to be added once there is room.
    if (!store.get().drafts.some((one) => one.id === id)) return FULL;
    empty(field.current);
    // What the status says of a text or a passage over av's cap was about the one before this.
    const { status } = store.get();
    const over = [words.textOver(limits.text), words.quoteOver(limits.args.riddle.selection)];
    if (over.includes(status)) store.send({ type: "say", status: "" });
    return "";
  };

  // One turn of every draft there is now. The ids go with it, so a turn that was refused or got no
  // answer is sent again under the same ids and the server files nothing twice.
  const send = async () => {
    // Asked of the store, not of what is drawn: a second press lands before the button is drawn disabled.
    if (store.get().sending) return;
    const kept = add();
    if (kept === REFUSED) return;
    const going = store.get().drafts.filter((draft) => !draft.gone);
    if (!going.length) return;
    // Read before the request: an answer that comes after newer thoughts must not replace them.
    const { gen } = store.get();
    // A full turn goes without the text typed: the alert that says so is this press's own, and
    // stays while the turn is under way. Once it is sent, the store says the text was left out.
    const left = kept === FULL;
    store.send({ type: "sending", left });
    const answer = await api.turn(turn.bodyOf(going).calls);
    const ids = going.map((draft) => draft.id);
    // The gen its request went out at, when the page's requests say it (`inTurn`).
    if (answer.ok) {
      store.send({ type: "sent", gen: answer.gen ?? gen, ids, left, thoughts: answer.thoughts, rev: answer.rev, agentConnected: answer.agentConnected });
    } else if (answer.said) {
      // The server's one sentence is for the whole turn, but a reply it names by its thought is
      // the draft that sentence is about: its row says so, and the alert names it first.
      store.send({ type: "refused", ids, blamedSaid: answer.said, ...refusalOf(going, answer.said, store.get().thoughts) });
    } else {
      store.send({ type: "unanswered", ids });
    }
  };

  // A press on a control of the bar leaves focus in the field, where the next words go. Send is
  // disabled while its turn is under way, and a removed control is gone: focus would be nowhere.
  const toField = () => field.current.focus();

  const remove = (id, event) => {
    const row = event.currentTarget.closest("li");
    const next = (row.nextElementSibling ?? row.previousElementSibling)?.querySelector("button");
    store.send({ type: "undraft", id });
    (next ?? field.current).focus();
  };

  // Shows the first thought the owner has not seen, which is then seen: its passage, lit, or its
  // card when it stands by none (it is on the whole note, or its words are gone).
  const showFresh = (event) => {
    const { fresh: [id], thoughts } = store.get();
    const thought = thoughts.find((one) => one.id === id);
    const card = document.querySelector(`.rd-card[data-thought="${id}"]`);
    if (thought?.here && thought.quote !== null) showPassage(id);
    else card?.scrollIntoView({ block: "nearest" });
    store.send({ type: "seen", id });
    // The keyboard, when the button has it, goes on to the card, where the answer is, at the first
    // button of the card's own: this button leaves with the last new thought. The page stays where
    // the press scrolled it.
    if (document.activeElement === event.currentTarget) (card?.querySelector(".rd-acts button") ?? field.current).focus({ preventScroll: true });
  };

  const keyed = (event) => {
    // Esc is the page's, wherever focus is. Every other key typed here is the field's alone.
    if (event.key === "Escape") {
      // The keyboard goes back to where `/` took it from, if that is still on the page; what was typed stays.
      const back = cameFrom.current;
      cameFrom.current = null;
      if (back?.isConnected && back !== document.body) back.focus();
      return;
    }
    event.stopPropagation();
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      send();
    }
  };

  // How many thoughts riddle answered outside the window, "" when none.
  const fresh = state.fresh.length ? words.fresh(state.fresh.length) : "";

  // A thoughts file the page cannot read is the owner's to keep and start over: the refused file
  // is offered as a download, and a press sets it aside as a backup before an empty one is written.
  const unreadable = words.unreadable(state.unreadKind);

  return (
    <div className="rd-bar">
      <div className="rd-bar-row">
        <div className="rd-bar-chip" title={CHIP_SAYS}>
          <span id={ABOUT} className="rd-bar-about">{words.targetOf(state.target, state.thoughts)}</span>
          {state.target.kind !== "note" && (
            <button
              type="button"
              className="av-button rd-bar-small"
              aria-label={WHOLE_NOTE}
              onClick={() => {
                store.send({ type: "untarget" });
                toField();
              }}
            >
              ×
            </button>
          )}
        </div>
        <textarea
          ref={field}
          id={FIELD}
          className="av-field rd-bar-field"
          aria-label={MESSAGE}
          aria-describedby={ABOUT}
          rows={1}
          placeholder={
            state.target.kind === "thought"
              ? PLACEHOLDER_THOUGHT(state.target.id)
              : state.target.kind === "passage"
                ? PLACEHOLDER_PASSAGE
                : PLACEHOLDER
          }
          defaultValue={keptText}
          onKeyDown={keyed}
          onBlur={() => {
            cameFrom.current = null;
          }}
        />
        <button
          type="button"
          className="av-button rd-bar-add"
          title={ADD_SAYS}
          onClick={() => {
            add();
            toField();
          }}
        >
          {ADD}
        </button>
        <button
          type="button"
          className="av-button rd-bar-send"
          data-variant="primary"
          disabled={state.sending}
          aria-busy={state.sending}
          onClick={() => {
            send();
            toField();
          }}
        >
          {words.sendLabel(state.drafts, state.sending)}
        </button>
      </div>
      {state.drafts.length > 0 && (
        // Named a list, since a reader drops the role of one whose stylesheet takes its markers away.
        <ul role="list" className="rd-bar-drafts" aria-label={DRAFTS}>
          {state.drafts.map((draft) => (
            <Draft key={draft.id} draft={draft} thoughts={state.thoughts} onRemove={(event) => remove(draft.id, event)} />
          ))}
        </ul>
      )}
      {state.alert && (
        <div role="alert" className="av-status rd-bar-line">
          {state.alert}
        </div>
      )}
      <Recovery api={api} store={store} said={unreadable} />
      <div className="rd-bar-lines">
        <div role="status" className="av-status rd-bar-line">
          {/* A sentence said again is a new element, so the same one twice is read out twice and
              comes in anew. With nothing said the line holds nothing, and takes no room. */}
          {state.status && <span key={state.saidAt} className="rd-bar-said-now">{state.status}</span>}
        </div>
        {/* No live region: the margin's own says each answer once. */}
        {fresh && (
          <div className="av-status rd-bar-line rd-bar-fresh">
            <label htmlFor={SHOWS}>{fresh}</label>
            <button type="button" id={SHOWS} className="av-button rd-bar-small" aria-label={`${SHOW} ${fresh}`} onClick={showFresh}>
              {SHOW}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

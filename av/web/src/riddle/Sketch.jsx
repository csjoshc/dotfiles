// The pictures an answer of riddle's may carry, each drawn from data the server checked: a chart,
// a flow, a comparison, a call stack, or a drawing in steps. Every word and number of a picture is
// on the page as text too, so it reads without the picture. All of it is riddle's, so all of it is
// a text child or an attribute React escapes; a drawing arrives as images the server made.
import "./Sketch.css";

import { useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";

import { amount, lineOf, slicesOf, stackAt, tracks } from "../../../client/riddle/lib/sketches.js";
import * as words from "../../../client/riddle/words.js";
import { usePage } from "./page.jsx";

// av's words in a sketch that words.js does not hold.
const CHARTS = { bar: "Bar chart", line: "Line chart", pie: "Pie chart", dot: "Dot chart" };
const BACK = "Back";
const NEXT = "Next";

// A chart is laid out in units of its own and scaled to its card.
const WIDTH = 280;
const ROW = 22; // the height of a bar's or a dot's row
const TRACK = WIDTH - 64; // how far a bar or a dot goes: the rest is room for its number
const HEIGHT = 120; // of a line chart
const RADIUS = 46; // of a pie
const DARK = "(prefers-color-scheme: dark)";

// A sketch's box: its title, then what it shows.
function Frame({ title, children }) {
  return (
    <figure className="rd-sketch">
      {title && <figcaption className="rd-title">{title}</figcaption>}
      {children}
    </figure>
  );
}

// Back, Next and which step is shown, for a sketch that is read a step at a time.
function Steps({ at, count, go }) {
  const back = useRef(null);
  const next = useRef(null);
  // A button that is disabled at an end gives up the focus it holds: the other one takes it, so
  // the keys that stepped there step back.
  useLayoutEffect(() => {
    const held = document.activeElement;
    if (held === next.current && at >= count) back.current.focus();
    else if (held === back.current && at <= 1) next.current.focus();
  }, [at, count]);
  return (
    <div className="rd-steps">
      <button type="button" className="av-button" ref={back} disabled={at <= 1} onClick={() => go(at - 1)}>{BACK}</button>
      <button type="button" className="av-button" ref={next} disabled={at >= count} onClick={() => go(at + 1)}>{NEXT}</button>
      <span className="rd-step">{words.stepOf(at, count)}</span>
    </div>
  );
}

// The step of a sketch that is shown, from 1, and how to go to another. A sketch may come again
// with fewer steps than the one shown: its last one is shown then.
function useStep(count) {
  const [at, setAt] = useState(1);
  return [Math.max(1, Math.min(at, count)), setAt];
}

// A bar from zero, or a dot on a track from the least to the greatest: a row a point, its number beside it.
function Rows({ points, type }) {
  return tracks(points, type).map((point, i) => {
    const y = i * ROW + ROW / 2;
    const x = type === "bar" ? point.at * TRACK : 4 + point.at * (TRACK - 8);
    return (
      <g key={i}>
        {type === "bar" ? (
          <rect className="rd-ink" x="0" y={y - 6} width={Math.max(x, 1)} height="12" rx="2" />
        ) : (
          <>
            <line className="rd-rule" x1="0" x2={TRACK} y1={y} y2={y} />
            <circle className="rd-ink" cx={x} cy={y} r="4" />
          </>
        )}
        <text x={type === "bar" ? x + 6 : TRACK + 6} y={y + 4}>{amount(point.value)}</text>
      </g>
    );
  });
}

function Line({ points }) {
  const placed = lineOf(points, WIDTH, HEIGHT, 28);
  // Past a few points their numbers would run into each other; the table under the chart has them all.
  const numbered = points.length <= 6;
  return (
    <>
      <polyline className="rd-stroke" points={placed.map((point) => `${point.x},${point.y}`).join(" ")} />
      {placed.map((point, i) => (
        <g key={i}>
          <circle className="rd-ink" cx={point.x} cy={point.y} r="3" />
          {numbered && <text x={point.x} y={point.below ? point.y + 16 : point.y - 8} textAnchor="middle">{amount(point.value)}</text>}
        </g>
      ))}
    </>
  );
}

function Pie({ points }) {
  let turned = 0;
  return slicesOf(points, RADIUS).map((slice, i) => {
    // The slice's number stands outside it, on the line through its middle.
    const middle = (turned + slice.share / 2) * 2 * Math.PI;
    turned += slice.share;
    const x = Math.sin(middle) * (RADIUS + 10);
    const y = -Math.cos(middle) * (RADIUS + 10);
    return slice.d && (
      <g key={i}>
        <path className="rd-ink rd-slice" d={slice.d} />
        <text x={x} y={y + 4} textAnchor={x > 4 ? "start" : x < -4 ? "end" : "middle"}>{amount(slice.value)}</text>
      </g>
    );
  });
}

function Chart({ sketch }) {
  const { type, points, unit, title } = sketch;
  if (!Object.hasOwn(CHARTS, type)) return null;
  const box = type === "line" ? `0 0 ${WIDTH} ${HEIGHT}` : type === "pie" ? `${-WIDTH / 2} -70 ${WIDTH} 140` : `0 0 ${WIDTH} ${points.length * ROW}`;
  return (
    <Frame title={title}>
      <svg className="rd-chart" role="img" aria-label={title ? `${CHARTS[type]}: ${title}` : CHARTS[type]} viewBox={box}>
        {type === "line" ? <Line points={points} /> : type === "pie" ? <Pie points={points} /> : <Rows points={points} type={type} />}
      </svg>
      <table className="rd-points">
        <tbody>
          {points.map((point, i) => (
            <tr key={i}>
              <th scope="row">{point.label}</th>
              <td>{amount(point.value, unit)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Frame>
  );
}

function Flow({ sketch }) {
  return (
    <Frame title={sketch.title}>
      <ol className="rd-flow">
        {sketch.steps.map((step, i) => <li key={i}>{step}</li>)}
      </ol>
    </Frame>
  );
}

function Compare({ sketch }) {
  const { columns } = sketch;
  const rows = Math.max(...columns.map((column) => column.items.length));
  return (
    <Frame title={sketch.title}>
      <table className="rd-compare">
        <thead>
          <tr>{columns.map((column, i) => <th key={i} scope="col">{column.label}</th>)}</tr>
        </thead>
        <tbody>
          {Array.from({ length: rows }, (_, row) => (
            <tr key={row}>{columns.map((column, i) => <td key={i}>{column.items[row] ?? ""}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </Frame>
  );
}

function Stack({ sketch }) {
  const { frames } = sketch;
  const [stage, setStage] = useStep(frames.length * 2);
  const { pushed, returned, said } = stackAt(frames, stage);
  // The calls on the stack at this stage, the newest on top. One that returns is there for the stage it returns in.
  const held = frames.slice(0, pushed - Math.max(0, returned - 1));
  return (
    <Frame title={sketch.title}>
      <ol className="rd-stack" reversed>
        {held.map((frame, i) => <li key={i} className={i === held.length - 1 ? "rd-now" : undefined}>{frame.call}</li>).reverse()}
      </ol>
      <p className="rd-says" aria-live="polite">{said}</p>
      <Steps at={stage} count={frames.length * 2} go={setStage} />
    </Frame>
  );
}

// The page's theme: the one chosen for av's pages when there is one, else the system's.
function themeNow() {
  const chosen = document.documentElement.dataset.avTheme;
  if (chosen === "light" || chosen === "dark") return chosen;
  return matchMedia(DARK).matches ? "dark" : "light";
}

function followTheme(changed) {
  const root = new MutationObserver(changed);
  root.observe(document.documentElement, { attributes: true, attributeFilter: ["data-av-theme"] });
  const system = matchMedia(DARK);
  system.addEventListener("change", changed);
  return () => {
    root.disconnect();
    system.removeEventListener("change", changed);
  };
}

// A drawing is one image a step, made by the server in each theme's inks: the page shows the step's
// image in the theme it is in, and asks for the other one's when the theme changes.
// What a drawing with no caption is called, so its image is never one with nothing said of it.
const DRAWING = "A drawing by riddle";

function Drawing({ sketch }) {
  const { api } = usePage();
  const theme = useSyncExternalStore(followTheme, themeNow);
  const { steps } = sketch;
  const [at, setAt] = useStep(steps.length);
  const step = steps[at - 1];
  if (!step) return null;
  return (
    <div className="rd-sketch">
      <figure className="rd-figure">
        <img className="rd-drawing" src={api.drawingUrl(step.src[theme])} alt={step.caption || DRAWING} loading="lazy" decoding="async" />
        {step.caption && <figcaption aria-live="polite">{step.caption}</figcaption>}
      </figure>
      {steps.length > 1 && <Steps at={at} count={steps.length} go={setAt} />}
    </div>
  );
}

const KINDS = { chart: Chart, flow: Flow, compare: Compare, stack: Stack, drawing: Drawing };

/** The picture of a sketch as the page was sent it; nothing for a kind this page does not draw. */
export function Sketch({ sketch }) {
  const Kind = Object.hasOwn(KINDS, sketch?.kind) ? KINDS[sketch.kind] : null;
  return Kind ? <Kind sketch={sketch} /> : null;
}

// Shared focus and keyboard-target helpers: focusables, pageStops, typing, and useFocusKept.
import { useRef } from "react";
import { render } from "@testing-library/react";

import { focusables, pageStops, typing, useFocusKept } from "./focus.js";

describe("typing", () => {
  it("detects inputs, textareas, selects, and contenteditable descendants", () => {
    const { container } = render(
      <div>
        <input id="i" />
        <textarea id="t" />
        <select id="s" />
        <div id="ce" contentEditable="true">
          <span id="ce-child">text</span>
        </div>
        <button id="b" type="button">
          click
        </button>
      </div>,
    );
    expect(typing(container.querySelector("#i"))).toBe(true);
    expect(typing(container.querySelector("#t"))).toBe(true);
    expect(typing(container.querySelector("#s"))).toBe(true);
    expect(typing(container.querySelector("#ce-child"))).toBe(true);
    expect(typing(container.querySelector("#b"))).toBe(false);
    expect(typing(null)).toBe(false);
  });
});

describe("focusables and pageStops", () => {
  it("finds visible enabled tab stops and excludes focus guards and card summaries", () => {
    const { container } = render(
      <div>
        <button id="ok" type="button">
          ok
        </button>
        <button id="off" type="button" disabled>
          off
        </button>
        <div id="neg" tabIndex={-1}>
          neg
        </div>
        <a id="link" href="#top">
          link
        </a>
        <details>
          <summary id="sum" tabIndex={0}>
            More
          </summary>
        </details>
        <div data-base-ui-focus-guard="">
          <button id="guard" type="button">
            guard
          </button>
        </div>
        <div className="card-summary">
          <button id="summary-btn" type="button">
            summary
          </button>
        </div>
      </div>,
    );
    for (const el of container.querySelectorAll("*")) {
      el.checkVisibility = () => true;
    }
    expect(focusables(container).map((el) => el.id)).toEqual(["ok", "link", "sum", "guard", "summary-btn"]);
    expect(pageStops().map((el) => el.id)).toEqual(["ok", "link", "sum"]);
  });
});

describe("useFocusKept", () => {
  function Host({ show }) {
    const root = useRef(null);
    const watch = useFocusKept(root);
    return (
      <div ref={root} id="host" tabIndex={-1}>
        {show && (
          <button ref={watch} id="gone" type="button">
            Remove me
          </button>
        )}
      </div>
    );
  }

  it("moves focus to the container when a focused watched control unmounts", () => {
    const { rerender } = render(<Host show />);
    document.getElementById("gone").focus();
    expect(document.activeElement.id).toBe("gone");

    rerender(<Host show={false} />);
    expect(document.activeElement.id).toBe("host");
  });
});

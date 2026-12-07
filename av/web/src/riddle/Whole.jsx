// A view or part of a view that cannot be drawn says so in its own place, and what stands around it
// still shows. Used by main.jsx for each top-level view (with the default reload alert) and by
// Cards.jsx for parts drawn from incoming data (passing `of` so they retry when that data changes,
// and `instead` for an inline fallback).
import { Component } from "react";

const DEFAULT_INSTEAD = (
  <p role="alert" className="av-status">
    This part of the page could not be drawn. Reload the page.
  </p>
);

/**
 * Draws its children, or `instead` (defaulting to a reload alert) when one of them cannot be drawn.
 * When `of` is given and changes to another value than the one they failed on, they are drawn again.
 * A part that can be drawn is never drawn anew for a new `of`: it keeps what it holds and focus.
 */
export class Whole extends Component {
  state = { failed: false, of: this.props.of };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  static getDerivedStateFromProps(props, state) {
    return props.of === state.of ? null : { failed: false, of: props.of };
  }

  render() {
    return this.state.failed ? (this.props.instead ?? DEFAULT_INSTEAD) : this.props.children;
  }
}

// A part of a view that cannot be drawn says so in its own place, and what stands around it still
// shows. main.jsx holds each view of the page in a boundary of its own; this one is for a part
// that is drawn from data the page was sent (a card from its thought, a sketch from what a message
// holds), so it is tried again when that data is other than the one it failed on.
import { Component } from "react";

/**
 * Draws its children, or `instead` when one of them cannot be drawn. `of` is what they are drawn
 * from: once it is another value than the one they failed on, they are drawn again. A part that
 * can be drawn is never drawn anew for a new `of`: it keeps what it holds and the focus in it.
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
    return this.state.failed ? this.props.instead : this.props.children;
  }
}

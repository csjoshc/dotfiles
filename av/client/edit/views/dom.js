// The DOM plumbing every view of the editor draws with, and no more. No imports.

// An element of `tag`. Each of `props` is set as its property where it has one of that name
// (`className`, `textContent`) and as an attribute where it has none (`aria-live`, `data-lines`);
// `children` are nodes, or strings that become text.
export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name in node) node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children);
  return node;
}

// Hear `type` on `target`, under `options` when given. The answer takes the listener off.
export function on(target, type, handler, options) {
  target.addEventListener(type, handler, options);
  return () => target.removeEventListener(type, handler, options);
}

// Call `draw` with what `select` answers of the state each time it answers another value than the
// last (by ===), and not at the call itself: a view makes its first draw on its own. The answer
// ends the watch.
export function watch(store, select, draw) {
  let last = select(store.getState());
  return store.subscribe(() => {
    const now = select(store.getState());
    if (now === last) return;
    last = now;
    draw(now);
  });
}

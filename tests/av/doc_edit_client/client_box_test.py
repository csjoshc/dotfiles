"""The edit box's mount, on a stand-in page: what the mount puts on the page comes off again with
its answer. The box's drawing is the component test's; this reads only what outlives the box."""

# The page is an EventTarget that counts its listeners; the elements are as bare as the mount of a
# box with no block open needs them.
MOUNTED = """
const make = (tag) => {
  const node = new EventTarget();
  return Object.assign(node, {
    localName: tag, dataset: {}, children: [], attributes: {}, parent: null, isConnected: false,
    append(...nodes) { for (const child of nodes) { child.parent = this; this.children.push(child); } },
    remove() { if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; },
    setAttribute(name, value) { this.attributes[name] = value; },
    getAttribute(name) { return this.attributes[name] ?? null; },
    removeAttribute(name) { delete this.attributes[name]; },
    contains: () => false,
  });
};
globalThis.document = { createElement: make };
globalThis.MutationObserver = class { observe() {} disconnect() {} };
const page = make("html");
const listening = {};
const add = page.addEventListener.bind(page);
const drop = page.removeEventListener.bind(page);
page.addEventListener = (type, ...rest) => { listening[type] = (listening[type] ?? 0) + 1; add(type, ...rest); };
page.removeEventListener = (type, ...rest) => { listening[type] -= 1; drop(type, ...rest); };
const root = make("div");
page.querySelector = () => root;
page.head = make("head");
const { createStore } = await load("state/store.js");
const { mount } = await load("views/box.js");
const unmount = mount(createStore(), { document: page });
const mounted = { listening: { ...listening }, styles: page.head.children.length };
unmount();
return { mounted, unmounted: { listening, styles: page.head.children.length } };
"""


def test_the_mount_takes_off_what_it_put_on_the_page(run_node):
    got = run_node(MOUNTED)
    assert got["mounted"] == {"listening": {"av:beforedoc": 1, "mouseup": 1}, "styles": 1}
    assert got["unmounted"] == {"listening": {"av:beforedoc": 0, "mouseup": 0}, "styles": 0}

// The box's mount on a page (happy-dom): what it puts on the document, the store and the doc is
// taken off by the unmount mount answers.

import { mount } from "../../client/edit/views/box.js";

const store = () => ({
  getState: () => ({ block: null, file: null }),
  dispatch() {},
  subscribe: () => () => {},
  actions: {},
});

it("leaves one mouseup listener on the page when it is mounted after an unmount", () => {
  document.body.innerHTML = '<div class="av-doc"></div>';
  let heard = 0;
  document.getSelection = () => {
    heard += 1;
    return null;
  };
  mount(store(), { document })();
  mount(store(), { document });
  document.dispatchEvent(new MouseEvent("mouseup"));
  expect(heard).toBe(1);
});

// An address read again goes through the store's own actions: Back and a hand-edited hash alike.
// The List's sort is the store's, so an address that names none puts it back to the default.
import { apply } from "./App.jsx";
import { decode } from "./state/url.js";
import { initialState, setListSort } from "./state/store.js";

describe("the address applied", () => {
  it("restores the List's default sort when the address names none", () => {
    const dispatch = vi.fn();
    const state = { ...initialState({ view: "list" }), listSort: { by: "title", way: "descending" } };

    apply(decode("view=list"), state, dispatch);

    expect(dispatch).toHaveBeenCalledWith(setListSort(null));
  });

  it("applies the sort the address names", () => {
    const dispatch = vi.fn();

    apply(decode("view=list&sort=-title"), initialState(), dispatch);

    expect(dispatch).toHaveBeenCalledWith(setListSort({ by: "title", way: "descending" }));
  });
});

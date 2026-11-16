"""nccd.py's arithmetic on graphs small enough to count by hand, and its two outputs on this checkout."""

import nccd
import pytest
import reads

# A balanced binary tree of seven: the root brings all 7, each of two branches 3, each of four leaves 1.
TREE = {"a": {"b", "c"}, "b": {"d", "e"}, "c": {"f", "g"}}
RING = {"a": {"b"}, "b": {"c"}, "c": {"a"}}


@pytest.mark.pure
def test_ccd_is_each_folder_plus_all_it_reaches_summed():
    assert nccd.ccd(TREE, list("abcdefg")) == 17
    assert nccd.ccd({"a": {"b"}, "b": {"c"}, "c": {"d"}}, list("abcd")) == 10  # a chain: 4 + 3 + 2 + 1
    assert nccd.ccd({}, list("abcd")) == 4  # no links: each folder alone
    assert nccd.ccd(RING, list("abc")) == 9  # a ring: every folder brings all three


@pytest.mark.pure
def test_nccd_of_a_balanced_binary_tree_is_one():
    assert nccd.tree_ccd(7) == 17
    assert nccd.tree_ccd(15) == 49  # 15 + 2*7 + 4*3 + 8*1
    assert nccd.ccd(TREE, list("abcdefg")) / nccd.tree_ccd(7) == 1.0


@pytest.mark.pure
def test_a_cycle_lists_the_folders_on_it_and_no_other():
    graph = {**RING, "d": {"a"}, "e": {"f"}, "f": {"e"}}
    assert nccd.cycles(graph, list("abcdefg")) == [["a", "b", "c"], ["e", "f"]]
    assert nccd.cycles(TREE, list("abcdefg")) == []


@pytest.mark.pure
def test_a_cut_is_worth_the_ccd_its_link_costs():
    # d reads the ring, so d brings 4 and the ring's three bring 3 each: 13. Without d -> a, d brings 1: 10.
    graph = {**RING, "d": {"a"}}
    assert nccd.ccd(graph, list("abcd")) == 13
    assert nccd.cuts(graph, list("abcd"))[("d", "a")] == 3
    assert nccd.cuts(graph, list("abcd"))[("a", "b")] == 5  # the ring opens into a chain, 1 + 3 + 2, and d brings 2: 8


@pytest.mark.pure
def test_the_way_out_of_a_cycle_points_up_the_links_with_the_fewest_reads():
    assert nccd.way_out(["a", "b", "c"], {("a", "b"): 3, ("b", "c"): 2, ("c", "a"): 1}) == (["a", "b", "c"], [("c", "a")])
    # Two rings share b: a over b costs the 2 reads of b -> a, b over d the 1 read of d -> b.
    weight = {("a", "b"): 4, ("b", "a"): 2, ("b", "d"): 3, ("d", "b"): 1, ("x", "a"): 9}
    assert nccd.way_out(["a", "b", "d"], weight) == (["a", "b", "d"], [("b", "a"), ("d", "b")])


@pytest.mark.pure
def test_the_graph_links_top_level_folders_and_counts_the_reads_behind_each_link():
    crossings = [("a/x.py", "b/y.py"), ("a/z.sh", "b/lib/"), ("bootstrap.sh", "a/x.py")]
    graph, weight = nccd.graph(crossings)
    assert graph == {"a": {"b"}, ".": {"a"}}
    assert weight == {("a", "b"): 2, (".", "a"): 1}


@pytest.mark.pure
def test_the_report_counts_every_top_level_folder_of_this_checkout(capsys):
    assert nccd.main([]) == 0
    out = capsys.readouterr().out
    assert out.startswith(f"folders {len({reads.folder(p) for p in reads.TRACKED})}, ")
    assert "\nCCD " in out and " NCCD " in out


@pytest.mark.pure
def test_two_folder_names_print_the_reads_behind_their_link(capsys):
    src, path = reads.crossings()[0]
    assert nccd.main([reads.folder(src), reads.folder(path)]) == 0
    assert f"{src} -> {path}\n" in capsys.readouterr().out

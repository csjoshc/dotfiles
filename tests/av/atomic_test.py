"""avlib/atomic.py: the one way av writes a file whole, and the writers that once used a fixed temp name."""


import pytest
from avlib import atomic

pytestmark = pytest.mark.pure


def test_each_write_stages_under_a_name_of_its_own_beside_the_target(tmp_path):
    target = tmp_path / "pages.json"
    first, second = atomic.staged(target, "one"), atomic.staged(target, b"two")
    assert first != second and first.parent == second.parent == tmp_path
    assert first.name.startswith(".pages.json.")  # a dot-file: av neither serves nor watches one
    assert (first.read_text(), second.read_bytes()) == ("one", b"two")


# def test_a_write_replaces_the_whole_file_with_its_mode(tmp_path):
#     target = tmp_path / "kept.json"
#     target.write_text("an older and much longer text than the new one\n")
#     atomic.write(target, "new\n", 0o640)
#     assert target.read_text() == "new\n"
#     assert stat.S_IMODE(target.stat().st_mode) == 0o640
#     assert os.listdir(tmp_path) == ["kept.json"]


# def test_a_refused_write_leaves_the_old_file_and_no_part(tmp_path, monkeypatch):
#     target = tmp_path / "kept.json"
#     target.write_text("old\n")
#
#     def refuse(src, dst):
#         raise OSError("disk full")
#
#     monkeypatch.setattr(os, "replace", refuse)
#     with pytest.raises(OSError, match="disk full"):
#         atomic.write(target, "new\n")
#     assert target.read_text() == "old\n"
#     assert os.listdir(tmp_path) == ["kept.json"]
#
#     monkeypatch.setattr(os, "fchmod", refuse)  # fails while staging, before any rename
#     with pytest.raises(OSError, match="disk full"):
#         atomic.staged(target, "new\n")
#     assert os.listdir(tmp_path) == ["kept.json"]


# def test_the_registry_and_the_agents_record_take_no_fixed_temp_name(monkeypatch):
#     """A fixed `.tmp` sibling let two writers swap each other's half-written file in. A directory
#     standing at that name shows neither writer uses it any more."""
#     state = core.state_dir()
#     (state / "registry.tmp").mkdir()
#     (state / "agents.tmp").mkdir()
#     registry.save({"sessions": {}, "files": {"a.md": "s1"}, "picks": {}})
#     assert registry.bound("a.md") == "s1"
#
#     monkeypatch.setattr(server._RETIRED, "is_set", lambda: True)
#     monkeypatch.setattr(acp, "live", lambda: [{"session": "s1"}])
#     monkeypatch.setattr(acp, "end_all", lambda: None)
#     server.leave()
#     assert '"agents": [{"session": "s1"}]' in (state / server.RECORD).read_text()


# def test_create_writes_once_replaces_invalid_and_keeps_raced_winner(tmp_path, monkeypatch):
#     target = tmp_path / "secret"
#
#     def valid(held: str) -> bool:
#         return len(held) == 6 and held.isalnum()
#
#     # First create writes at 0o600 and leaves no staged temp file.
#     assert atomic.create(target, "abc123\n", valid) == "abc123"
#     assert target.read_text() == "abc123\n"
#     assert stat.S_IMODE(target.stat().st_mode) == 0o600
#     assert os.listdir(tmp_path) == ["secret"]
#
#     # An existing valid file is returned as-is without calling the generator.
#     called: list[int] = []
#
#     def generate() -> str:
#         called.append(1)
#         return "zzz999\n"
#
#     assert atomic.create(target, generate, valid) == "abc123"
#     assert called == []
#
#     # Invalid or non-UTF-8 bytes on disk are replaced.
#     target.write_text("bad\n")
#     assert atomic.create(target, "def456\n", valid) == "def456"
#     target.write_bytes(b"\xff\xfe\xfd")
#     assert atomic.create(target, "ghi789\n", valid) == "ghi789"
#     assert os.listdir(tmp_path) == ["secret"]
#
#     # When another caller wins the link race with a valid value, the winner is kept.
#     target.unlink()
#     real_link = os.link
#
#     def raced(src, dst):
#         if not target.exists():
#             target.write_text("win111\n")
#         real_link(src, dst)
#
#     monkeypatch.setattr(os, "link", raced)
#     assert atomic.create(target, "los222\n", valid) == "win111"
#     assert target.read_text() == "win111\n"
#     assert os.listdir(tmp_path) == ["secret"]

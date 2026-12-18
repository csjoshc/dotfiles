"""A package scan resolves dependencies and unknown loads together."""

from tooling.coupling_support import Path, coupling


def test_package_report_parses_each_source_once_for_reads_and_unresolved_loads(monkeypatch):
    source = 'from pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n'
    parsed = []
    parse = coupling.ast.parse

    def counted(text, *args, **kwargs):
        if text == source:
            parsed.append(text)
        return parse(text, *args, **kwargs)

    monkeypatch.setattr(coupling.ast, "parse", counted)
    files = {"app/component.json": '{"components": [], "deps": []}', "app/main.py": source}
    coupling.package_report(coupling.listed(Path("."), files.keys()), files)
    assert parsed == [source]

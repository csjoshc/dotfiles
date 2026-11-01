"""Validate executable desktop suites and review captured acceptance evidence."""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from assertions.review import review_report  # noqa: E402
from catalog import SUITES, SUPPORTED_FRONTENDS, required_sources  # noqa: E402


def catalog_errors():
    errors = []
    for suite, cases in SUITES.items():
        if not cases or len(cases) != len(set(cases)):
            errors.append(f'Empty or duplicate catalog membership: {suite}')
        if any(not isinstance(case, str) or re.fullmatch(r'[a-z]+(?:-[a-z]+)*', case) is None
               for case in cases):
            errors.append(f'Invalid case ID in executable suite: {suite}')
    return errors


def provenance_errors(report, root=ROOT):
    errors = []
    if report.get('schema') != 3:
        return ['Current acceptance requires schema 3 source/settings provenance']
    commit = report.get('commit')
    if not isinstance(commit, str) or re.fullmatch(r'[0-9a-f]{40}', commit) is None:
        errors.append('Missing or invalid tested commit')
    required = set(required_sources(report.get('frontend'), report.get('suite')))
    for field in ('source_hashes', 'source_hashes_end'):
        hashes = report.get(field)
        if not isinstance(hashes, dict) or set(hashes) != required:
            errors.append(f'{field}: required canonical manifest missing or unexpected paths')
            continue
        for name in required:
            path = (root / name).resolve()
            if not path.is_relative_to(root.resolve()) or not path.is_file():
                errors.append(f'{field}: missing or escaped source: {name}')
            elif not isinstance(hashes[name], str) or hashes[name].lower() != hashlib.sha256(path.read_bytes()).hexdigest():
                errors.append(f'{field}: source changed: {name}')
    before, after = report.get('settings_hashes'), report.get('settings_hashes_end')
    if not isinstance(before, dict) or not before or before != after:
        errors.append('Settings start/end hashes missing or changed')
    elif any(not isinstance(name, str) or name not in {'terminal-stable', 'terminal-unpackaged', 'wezterm-config', 'wezterm-local'}
             or not isinstance(value, str) or (re.fullmatch(r'[a-fA-F0-9]{64}', value) is None
                                               and not (name == 'wezterm-local' and value == 'absent'))
             for name, value in before.items()):
        errors.append('Settings provenance must contain logical names and SHA-256 hashes')
    elif report.get('frontend') == 'WezTerm' and set(before) != {'wezterm-config', 'wezterm-local'}:
        errors.append('Missing WezTerm configuration provenance')
    elif report.get('frontend') == 'Terminal' and not set(before) <= {'terminal-stable', 'terminal-unpackaged'}:
        errors.append('Missing Terminal settings provenance')
    if report.get('frontend') == 'WezTerm':
        overlay = root / 'wezterm/local.lua'
        resolved = overlay.resolve()
        if not resolved.is_relative_to(root.resolve()):
            errors.append('WezTerm optional overlay escapes repository')
        elif (overlay.exists() or overlay.is_symlink()) and not overlay.is_file():
            errors.append('WezTerm optional overlay is present but is not a readable configuration file')
        else:
            current = hashlib.sha256(overlay.read_bytes()).hexdigest() if overlay.is_file() else 'absent'
            observed = before.get('wezterm-local') if isinstance(before, dict) else None
            if not isinstance(observed, str) or observed.lower() != current:
                errors.append('WezTerm optional overlay presence/content changed or unrecorded')
    if not report.get('started_at') or not report.get('completed_at'):
        errors.append('Missing run start/completion timestamps')
    return errors


MATRIX = frozenset((frontend, suite) for suite, frontends in SUPPORTED_FRONTENDS.items()
                   for frontend in frontends)


def acceptance_errors(run_dirs, root=ROOT, *, require_matrix=True):
    """Review whole explicitly selected runs; never merge cases across runs."""
    errors, selected = [], set()
    for directory in run_dirs:
        directory = Path(directory)
        try:
            report = json.loads((directory / 'report.json').read_text(encoding='utf-8-sig'))
            pair = (report.get('frontend'), report.get('suite'))
            if pair not in MATRIX:
                raise ValueError(f'Unknown frontend/suite: {pair}')
            if pair in selected:
                errors.append(f'Duplicate explicitly selected run for {pair}')
            selected.add(pair)
            summary = review_report(report, directory)
            if not summary['complete']:
                errors.append(f'{directory}: fresh review incomplete: {summary}')
            errors.extend(f'{directory}: {error}' for error in provenance_errors(report, root))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            errors.append(f'{directory}: invalid run: {error}')
    if require_matrix:
        errors.extend(f'Missing explicitly selected run: {pair}' for pair in sorted(MATRIX - selected))
    return errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--acceptance', action='store_true')
    mode.add_argument('--selected-runs', action='store_true',
                      help='Review current explicitly selected registered runs; does not certify planned parity')
    parser.add_argument('--reports', nargs='+', type=Path, default=[])
    args = parser.parse_args()
    if args.reports and not (args.acceptance or args.selected_runs):
        parser.error('--reports requires --acceptance or --selected-runs')
    if args.selected_runs:
        if not args.reports:
            parser.error('--selected-runs requires explicit --reports')
        failures = acceptance_errors(args.reports, require_matrix=False)
        print('\n'.join(failures) if failures else
              'Selected currently registered desktop runs reviewed; not full parity or physical acceptance.')
        raise SystemExit(bool(failures))
    failures = catalog_errors()
    for frontend, suite in MATRIX:
        try:
            for source in required_sources(frontend, suite):
                if not (ROOT / source).is_file():
                    failures.append(f'Missing source for {frontend}/{suite}: {source}')
        except ValueError as error:
            failures.append(str(error))
    if args.acceptance:
        failures += acceptance_errors(args.reports)
    print('\n'.join(failures) if failures else
          f'{sum(map(len, SUITES.values()))} cases registered across {len(MATRIX)} supported frontend/suite runs.')
    if not args.acceptance:
        print('Planned capabilities are excluded from executable suites; run --acceptance with explicit evidence for full desktop acceptance.')
    raise SystemExit(bool(failures))

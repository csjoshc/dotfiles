"""Platform-neutral receipt and screenshot review. Never drives an application."""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalog import MACRO_CASES, SUITES
from fixtures.receipts import write_receipt
from scenarios.native import KEYS, PASTE


def check_macro(case, evidence, nonce, profile, frontend):
    if case.startswith('shell-'):
        return evidence['actual'] == {'shell-word-left': 'one Xtwo', 'shell-word-right': 'one Xtwo',
                                     'shell-delete-word': 'one ', 'shell-delete-line': ''}[case]
    if case == 'macro-cleanup':
        return evidence['source_private'] and all(row['exit'] == 0 and row['lease_id'] and row['holder']
                                                 for row in evidence['returns'])
    if case in {'macro-clone-right', 'macro-clone-down', 'macro-menu-clone', 'macro-fanout', 'macro-source'}:
        source, fixture = evidence['source'], evidence['fixture']
        if not (valid_receipt(source, nonce, profile, frontend) and source['head'] == fixture['head']
                and source['common'] == fixture['common'] and source['cwd'] == fixture['repo']
                and source['private_uncommitted'] is True):
            return False
        if case == 'macro-source':
            return True
        children = evidence['children'] if case == 'macro-fanout' else [evidence['child']]
        if not children or any(not valid_receipt(child, nonce, profile, frontend)
            or child['pid'] == source['pid'] or child['tty'] == source['tty'] or child['pane'] == source['pane']
            or not child['cwd'].startswith(fixture['pool'] + '/') or child['private_uncommitted'] is not False
            or child['head'] != source['head'] or child['common'] != source['common']
            or child['argv'] != source['argv'] for child in children):
            return False
        if case == 'macro-fanout':
            return (len(children) + 1 == evidence['expected'] == len(evidence['panes'])
                    and 2 <= evidence['expected'] <= 8 and evidence['active'] == source['pane']
                    and all(len({child[key] for child in children}) == len(children)
                            for key in ('pid', 'tty', 'cwd', 'pane')))
        axis, size, cross = ('y', 'h', 'x') if case == 'macro-clone-down' else ('x', 'w', 'y')
        first = next(pane for pane in evidence['panes'] if pane['id'] == source['pane'])
        second = next(pane for pane in evidence['panes'] if pane['id'] == children[0]['pane'])
        return second[axis] >= first[axis] + first[size] and abs(first[cross] - second[cross]) <= 1
    if case == 'macro-broadcast':
        return evidence == dict(on_source='42', on_child='42', off_source='', off_child='53')
    if case in {'macro-command-palette', 'macro-shortcut-help'}:
        if case == 'macro-shortcut-help' and frontend == 'WezTerm':
            return (evidence['help_filter'] == 'Font size bigger' and evidence['received'] == '48'
                    and evidence['same_source'] is True)
        return evidence['after_width'] < evidence['before_width'] and evidence['same_source'] is True
    if case == 'macro-select-pane':
        return evidence['selected'] == evidence['target'] != evidence['origin'] and evidence['cancelled'] == evidence['target']
    if case == 'macro-swap-pane':
        return evidence['before'] != evidence['after'] and evidence['after'] == evidence['other_before']
    if case == 'macro-agent-waiting':
        return evidence['state'] == 'waiting' and evidence['active'] != evidence['target']
    if case == 'macro-agent-jump':
        return evidence['active'] == evidence['target'] and not evidence['state']
    if case == 'macro-agent-clear':
        return not evidence['state']
    if case == 'macro-quick-select':
        return evidence['clipboard'] == 'UI_TOKEN_' + nonce + '.txt'
    if case == 'macro-scrollback':
        return (evidence['path'].startswith(evidence['repo'] + '/.handoff/')
                and evidence['clipboard'] == evidence['path'] and 'TRACE_' + nonce in evidence['text'])
    if case == 'macro-help':
        return evidence['opened_mode'] == 1 and evidence['closed_mode'] == 0 and evidence['received'] == '48'
    if case == 'macro-image-redraw':
        return evidence['image']['returncode'] == 0 and evidence['same_worker'] is True
    if case == 'macro-workspace':
        return (evidence['cwd'] == evidence['project'] and evidence['created'] == evidence['reused']
                and evidence['created'] != evidence['original'] and evidence['session_count'] == 2
                and evidence['restored'] == evidence['original'] and evidence['cancelled'] == evidence['original'])
    return False


def valid_receipt(value, nonce, profile, frontend="Terminal"):
    return (isinstance(value, dict) and isinstance(value.get('profile'), str)
            and isinstance(value.get('tty'), str) and isinstance(value.get('cwd'), str)
            and value.get('nonce') == nonce and value['profile'].lower() == profile.lower()
            and bool(value.get('pane_session'))
            and (frontend != 'WezTerm' or str(value['pane_session']).isdigit())
            and value.get('tty', '').startswith('/dev/pts/')
            and type(value.get('pid')) is int and value['pid'] > 0
            and value.get('cwd', '').startswith('/'))


def check(case, evidence, nonce, profile, frontend="Terminal"):
    """Reject missing, contradictory or wrong-layer evidence; never trust 'sent'."""
    try:
        if case.startswith('restart-'):
            before, after = evidence['before'], evidence['after']
            workers = evidence['workers']
            closed = (bool(evidence['old_handles']) and not evidence['remaining_handles']
                      and evidence['close_method'] == 'configured close chord on each recorded last pane'
                      and len(workers) == 2 and {row['receipt']['label'] for row in workers} == {'source', 'moved'}
                      and len({row['receipt']['pid'] for row in workers}) == 2
                      and all(row['alive'] is False
                          and valid_receipt(row['receipt'], nonce, profile, frontend) for row in workers)
                      and any(row['receipt'] == before for row in workers))
            if case == 'restart-close':
                return closed
            snapshots = evidence['before_snapshot'], evidence['after_snapshot']
            fresh = (closed and valid_receipt(before, nonce, profile, frontend)
                     and valid_receipt(after, nonce, profile, frontend)
                     and before['pid'] != after['pid'] and before['started_at'] < after['started_at']
                     and before['cwd'] == after['cwd'] and after['label'] == 'source'
                     and evidence['new_handle'] not in evidence['old_handles']
                     and type(evidence['old_process']) is int and type(evidence['new_process']) is int
                     and (frontend != 'WezTerm' or evidence['old_process'] != evidence['new_process'])
                     and (frontend != 'Terminal' or before['pane_session'] != after['pane_session'])
                     and snapshots[0] == snapshots[1] and bool(snapshots[0]['sources'])
                     and bool(snapshots[0]['settings']))
            if case == 'restart-reopen':
                return fresh
            if case == 'restart-clean-state':
                if frontend == 'Terminal':
                    return (fresh and bool(evidence['initial_titles'])
                            and all(title and not title.startswith(('[processing]', '[waiting]', '[done]', '[failed]'))
                                    for title in evidence['initial_titles']))
                old_shell, new_shell = evidence['old_shell'], evidence['new_shell']
                fields = {'pid', 'start', 'tty', 'cwd', 'busy'}
                if any(set(shell) != fields | {'worker_pid'} or type(shell['pid']) is not int
                       or shell['pid'] <= 0 or not isinstance(shell['start'], str)
                       or not shell['start'].isdigit() or shell['busy'] is not True
                       for shell in (old_shell, new_shell)):
                    return False
                old_metadata = {key: old_shell[key] for key in fields}
                new_metadata = {key: new_shell[key] for key in fields}
                seed, remaining = evidence['stale_before'], evidence['stale_after']
                name = 'pane-' + after['pane_session'] + '.json'
                old_file = json.loads(seed['pane-' + before['pane_session'] + '.json'])
                new_file = json.loads(remaining[name])
                return (fresh and evidence['stale_prepared'] == seed
                        and seed['0'] == 'waiting:1' and seed['2147483647'] == 'done:1'
                        and old_file == old_metadata and old_file['busy'] is True
                        and old_shell['worker_pid'] == before['pid'] and new_shell['worker_pid'] == after['pid']
                        and old_shell['pid'] != new_shell['pid']
                        and int(old_shell['start']) < int(new_shell['start'])
                        and new_shell['tty'] == after['tty'] and new_shell['cwd'] == after['cwd']
                        and set(remaining) == {name} and new_file == new_metadata and new_file['busy'] is True)
            if case == 'restart-input':
                return fresh and bytes.fromhex(evidence['hex']) == ('REOPEN_' + nonce).encode()
            return False
        if case in MACRO_CASES:
            return check_macro(case, evidence, nonce, profile, frontend)
        if case == 'agent-processing':
            receipt = evidence['receipt']
            state = case.removeprefix('agent-')
            return (valid_receipt(receipt, nonce, profile, frontend)
                    and receipt['agent_status'] == dict(state=state, returncode=0)
                    and len(evidence['titles']) == 1
                    and evidence['titles'][0].startswith(f'[{state}] UAT · '))
        if case == 'agent-waiting':
            receipt = evidence['receipt']
            clear = evidence['clear_receipt']
            route = receipt['notification_route']
            if not (valid_receipt(receipt, nonce, profile, frontend)
                    and receipt['agent_status'] == dict(state='waiting', returncode=0)
                    and valid_receipt(clear, nonce, profile, frontend)
                    and clear['agent_status'] == dict(state='clear', returncode=0)
                    and clear['pane_session'] == receipt['pane_session']
                    and clear['pid'] == receipt['pid']
                    and evidence['target_tab'] != evidence['foreground_tab']
                    and evidence['focused_tab'] == evidence['target_tab']
                    and evidence['status_visible'] is True):
                return False
            if frontend == 'WezTerm':
                return (route['WEZTERM_PANE'] == receipt['pane_session']
                        and bool(route['WEZTERM_AGENT_STATUS_DIR'])
                        and evidence['cleared_after_focus'] is True
                        and evidence['cleared_after_signal'] is True
                        and all(isinstance(evidence.get(key), dict) for key in (
                            'background_window', 'focused_window', 'clear_window',
                            'background_capture', 'focused_capture', 'clear_capture'))
                        and evidence['screenshots'] == ['agent-waiting-focused.png',
                                                        'agent-waiting-cleared.png'])
            return (bool(route['WT_SESSION']) and not route['TMUX_PANE']
                    and evidence['target_title'].startswith('[waiting] UAT · ')
                    and not evidence['clear_title'].startswith('[waiting] UAT · ')
                    and evidence['cleared_after_focus'] is False
                    and evidence['cleared_after_signal'] is True
                    and evidence['screenshots'] == ['agent-waiting-focused.png',
                                                    'agent-waiting-cleared.png'])
        if case == 'font-fallback':
            expected = 'Ag\u03b1\u2713\u26a0\uf0fc'
            requested = evidence['requested_family']
            resolved = evidence['resolved']
            return (frontend == 'WezTerm' and requested == 'JetBrains Mono'
                    and evidence['text'] == expected and len(resolved) == len(expected)
                    and [row['char'] for row in resolved] == list(expected)
                    and all(type(row['glyph']) is int and row['glyph'] > 0
                            and isinstance(row['family'], str) and row['family'].strip() for row in resolved)
                    and any(row['family'] != requested for row in resolved)
                    and evidence['rendered_text'] == expected
                    and len(evidence['config_hash']) == 64)
        if case == 'image-transport':
            before, after = evidence['before'], evidence['after']
            image = after['image']
            return (valid_receipt(before, nonce, profile, frontend) and valid_receipt(after, nonce, profile, frontend)
                    and all(before[k] == after[k] for k in ('pid', 'tty', 'pane_session', 'cwd'))
                    and image['returncode'] == 0 and len(image['sha256']) == 64
                    and all(character in '0123456789abcdef' for character in image['sha256']))
        if case == 'move-pane-window':
            before, after = evidence['before'], evidence['after']
            return (valid_receipt(before, nonce, profile, frontend) and valid_receipt(after, nonce, profile, frontend)
                    and all(before[k] == after[k] for k in ('pid', 'tty', 'pane_session', 'cwd'))
                    and evidence['hex'] == '4d' and evidence['old_handle'] != evidence['new_handle']
                    and evidence['old']['tabs'] == evidence['new']['tabs'] == 1
                    and len(evidence['old']['panes']) == len(evidence['new']['panes']) == 1)
        if case in {'broadcast-on', 'broadcast-off'}:
            return (evidence['source'] == ('42' if case == 'broadcast-on' else '')
                    and evidence['child'] == ('42' if case == 'broadcast-on' else '53'))
        if case in KEYS:
            expected = KEYS[case]
            if frontend == 'WezTerm' and case in {'word-left', 'word-right'}:
                expected = '\x1b[1;5D' if case == 'word-left' else '\x1b[1;5C'
            return bytes.fromhex(evidence['hex']) == expected.encode('utf-8')
        if case == 'copy':
            return evidence['text'] == 'UAT_' + nonce
        if case == 'paste':
            actual = bytes.fromhex(evidence['hex']).replace(b'\r\n', b'\n').replace(b'\r', b'\n')
            return actual == b'\x1b[200~' + PASTE.encode('utf-8') + b'\x1b[201~'
        if case == 'source-ready':
            return (valid_receipt(evidence, nonce, profile, frontend) and evidence['label'] == 'source'
                    and evidence['cwd'].endswith('/.plan/live/terminal-uat-' + nonce))
        if case in {'move-tab-left', 'move-tab-right'}:
            before, after = evidence['before_ids'], evidence['tab_ids']
            return len(before) == len(set(before)) == 2 and after == before[::-1]
        if case == 'rename-tab':
            names = evidence['tab_names']
            expected = 'UAT_TAB_' + nonce
            return len(names) == 2 and names.count(expected) == 1
        if case in {'zoom-pane', 'unzoom-pane'}:
            return evidence['tabs'] == 1 and len(evidence['panes']) == (1 if case == 'zoom-pane' else 2)
        if case.startswith('font-'):
            before, after = evidence['before'], evidence['after']
            if not (valid_receipt(before, nonce, profile, frontend) and valid_receipt(after, nonce, profile, frontend)
                    and before['pid'] == after['pid'] and before['pane_session'] == after['pane_session']):
                return False
            if case == 'font-reset':
                return (before['columns'] < after['columns'] and
                        [after['columns'], after['rows']] == evidence['default'])
            return (after['columns'] < before['columns'] if case == 'font-larger'
                    else after['columns'] > before['columns'])
        if case in {'fullscreen', 'restore-fullscreen'}:
            before = evidence['before']['window'] if frontend == 'WezTerm' else evidence['before']['panes'][0]
            after = evidence['after']['window'] if frontend == 'WezTerm' else evidence['after']['panes'][0]
            if case == 'fullscreen':
                if frontend == 'WezTerm':
                    return (after['x'] == after['y'] == 0 and after['h'] > before['h']
                            and evidence['after']['panes'][0]['h'] > evidence['before']['panes'][0]['h'])
                return after['y'] < before['y'] and after['h'] > before['h']
            return all(abs(before[key] - after[key]) <= 2 for key in ('x', 'y', 'w', 'h'))
        if case in {'close-right', 'close-down', 'close-tab'}:
            return evidence['tabs'] == 1 and len(evidence['panes']) == 1
        if case in {'split-right', 'split-down', 'new-tab'}:
            source, child = evidence['source'], evidence['child']
            if not (valid_receipt(source, nonce, profile, frontend) and valid_receipt(child, nonce, profile, frontend)
                    and source['label'] == 'source' and source['pid'] != child['pid']
                    and source['pane_session'] != child['pane_session'] and source['tty'] != child['tty']
                    and source['cwd'] == child['cwd']):
                return False
            panes = evidence['panes']
            if case == 'new-tab':
                return evidence['tabs'] == 2 and len(panes) == 1 and child['label'] == 'tab'
            if evidence['tabs'] != 1 or len(panes) != 2:
                return False
            if any(p['w'] <= 0 or p['h'] <= 0 for p in panes):
                return False
            axis, cross, size = ('x', 'y', 'w') if case == 'split-right' else ('y', 'x', 'h')
            first, second = sorted(panes, key=lambda p: p[axis])
            return (second[axis] >= first[axis] + first[size] - 2
                    and abs(first[cross] - second[cross]) <= 3
                    and second['focused'] is True and first['focused'] is False
                    and child['label'] == ('right' if case == 'split-right' else 'down'))
    except (KeyError, TypeError, ValueError, StopIteration):
        return False
    return False


def fixture_colors_visible(colors):
    """Classify the screenshot histogram independently of the PNG decoder."""
    targets = ((239,68,68), (34,197,94), (59,130,246), (250,204,21))
    counts = [sum(count for count, color in colors
                  if all(abs(a - b) <= 20 for a, b in zip(color, target, strict=True)))
              for target in targets]
    # Equal-area quadrants must stay approximately equal after rendering. Merely
    # finding every color can accept a heavily clipped image at the viewport edge.
    return min(counts) >= 100 and min(counts) >= max(counts) * .8


def check_image_pixels(path):
    """Require four balanced fixture quadrants; encoder exit cannot prove redraw."""
    try:
        from PIL import Image
        with Image.open(path) as picture:
            colors = picture.convert('RGB').getcolors(picture.width * picture.height)
        return fixture_colors_visible(colors)
    except (ImportError, OSError, ValueError):
        return False


def evaluate(report):
    if report.get('frontend', 'Terminal') not in {'Terminal', 'WezTerm'}:
        raise ValueError('Unknown frontend')
    if report.get('suite', 'Native') not in SUITES:
        raise ValueError('Unknown desktop suite')
    cases = SUITES[report.get('suite', 'Native')]
    rows = report['cases']
    ids = [row['id'] for row in rows]
    if len(ids) != len(set(ids)) or any(case not in cases for case in ids):
        raise ValueError('Duplicate or unknown UAT case')
    by_id = {row['id']: row for row in rows}
    return [dict(id=case, status=('not_run' if case not in by_id else
                 'pass' if check(case, by_id[case].get('evidence', {}),
                                 report['nonce'], report['profile'], report.get('frontend', 'Terminal')) else 'fail')) for case in cases]


def check_performance(evidence):
    """Require received-byte roundtrips, bounded by the shared 1s input budget."""
    samples = evidence.get('samples_ms', [])
    return (evidence.get('operation') == 'ctrl-c' and len(samples) == 5
            and all(type(value) in {int, float} and math.isfinite(value)
                    and 0 < value <= 1000 for value in samples))


def screenshot_visible(path):
    """Reject unreadable or blank captures for every observed checkpoint."""
    try:
        from PIL import Image
        with Image.open(path) as picture:
            extrema = picture.convert('RGB').getextrema()
            return picture.width > 1 and picture.height > 1 and any(low != high for low, high in extrema)
    except (ImportError, OSError, ValueError):
        return False


def screenshot_color_in_tab_strip(path, window, capture, target=(245, 161, 66)):
    """Find the rendered waiting-tab color inside the window's top strip."""
    try:
        from PIL import Image
        with Image.open(path) as picture:
            left = int(window['x'] - capture['x'])
            top = int(window['y'] - capture['y'])
            right = min(picture.width, left + int(window['w']))
            bottom = min(picture.height, top + min(90, int(window['h'])))
            if left < 0 or top < 0 or right <= left or bottom <= top:
                return False
            pixels = picture.convert('RGB').crop((left, top, right, bottom)).load()
            count = 0
            for x in range(right - left):
                for y in range(bottom - top):
                    if all(abs(actual - expected) <= 24
                           for actual, expected in zip(pixels[x, y], target, strict=True)):
                        count += 1
            return count >= 16
    except (ImportError, KeyError, OSError, TypeError, ValueError):
        return False


def review_report(report, directory):
    """Pure aggregation over current receipts and artifacts; never read saved verdicts."""
    directory = Path(directory).resolve()
    results = evaluate(report)
    artifacts = []
    by_id = {row['id']: row for row in report['cases']}
    for row in results:
        observed = by_id.get(row['id'])
        if observed is None:
            continue
        name = observed.get('screenshot')
        if observed.get('screenshot_error') or not isinstance(name, str):
            artifacts.append(f"{row['id']}: missing screenshot or capture error")
        else:
            path = (directory / name).resolve()
            if not path.is_relative_to(directory) or not screenshot_visible(path):
                artifacts.append(f"{row['id']}: missing, escaped or blank screenshot")
        evidence = observed.get('evidence')
        extras = evidence.get('screenshots', []) if isinstance(evidence, dict) else []
        if not isinstance(extras, list):
            artifacts.append(f"{row['id']}: invalid follow-up screenshot list")
            continue
        for extra in extras:
            if not isinstance(extra, str):
                artifacts.append(f"{row['id']}: invalid follow-up screenshot path")
                continue
            path = (directory / extra).resolve()
            if not path.is_relative_to(directory) or not screenshot_visible(path):
                artifacts.append(f"{row['id']}: missing, escaped or blank follow-up screenshot")
        if row['id'] == 'agent-waiting' and row['status'] == 'pass' and report.get('frontend') == 'WezTerm':
            evidence = observed.get('evidence', {})
            try:
                paths = [(directory / name).resolve() for name in (
                    observed['screenshot'], *evidence['screenshots'])]
                if any(not path.is_relative_to(directory) for path in paths):
                    rendered, removed = False, False
                else:
                    background, focused, cleared = paths
                    rendered = screenshot_color_in_tab_strip(
                        background, evidence['background_window'], evidence['background_capture'])
                    removed = not screenshot_color_in_tab_strip(
                        focused, evidence['focused_window'], evidence['focused_capture']) and not screenshot_color_in_tab_strip(
                        cleared, evidence['clear_window'], evidence['clear_capture'])
            except (KeyError, IndexError, TypeError):
                rendered, removed = False, False
            if not rendered or not removed:
                row['status'] = 'fail'
                row['reason'] = 'Waiting color is missing from the background tab strip or remains after focus/clear'
        if row['id'] in {'image-transport', 'macro-image-redraw'} and row['status'] == 'pass':
            names = ('macro-image-before.png', 'macro-image-zoomed.png', 'macro-image-redraw.png') if row['id'] == 'macro-image-redraw' else ('image-transport.png',)
            if not all((directory / name).resolve().is_relative_to(directory)
                       and check_image_pixels(directory / name) for name in names):
                row['status'] = 'fail'
                row['reason'] = 'Captured desktop lacks the four fixture colors in required image frame(s)'
    errors = [report.get(key) for key in ('driver_error', 'clipboard_restore_error', 'settings_restore_error')
              if report.get(key)]
    if report.get('clipboard_restored') is False:
        errors.append('Clipboard was not restored')
    performance = (check_performance(report.get('performance', {}))
                   if report.get('suite') == 'Native' or 'performance' in report else None)
    return dict(results=results, performance_pass=performance,
                complete=all(row['status'] == 'pass' for row in results) and not errors
                         and not artifacts and performance is not False,
                scope='Synthetic desktop receipts and captured artifacts; not physical hardware or agent UAT',
                driver_errors=errors, artifact_errors=artifacts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review', type=Path, required=True)
    args = parser.parse_args()
    report = json.loads(args.review.read_text(encoding='utf-8-sig'))
    summary = review_report(report, args.review.parent)
    write_receipt(args.review.with_name('review.json'), summary)
    for row in summary['results']:
        print(f"{row['status'].upper():8} {row['id']}")
    return 0 if summary['complete'] else 1


if __name__ == '__main__':
    sys.exit(main())

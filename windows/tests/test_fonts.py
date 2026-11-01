"""Real archive/file contracts; tests never install fonts or modify the registry."""
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FONTS = ['Regular', 'Medium', 'Bold', 'Italic', 'BoldItalic']


class FontTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bootstrap font & ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = dict(os.environ, FONT_REPO=str(ROOT), FONT_TEST_ROOT=str(self.root),
                        LOCALAPPDATA=str(self.root / 'local'))

    def run_ps(self, body):
        return subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command',
            "$ErrorActionPreference='Stop'; . (Join-Path $env:FONT_REPO 'windows/lib/fonts.ps1'); " + body],
            env=self.env, capture_output=True, text=True)

    def archive(self, extra=None):
        path = self.root / 'font.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            for weight in FONTS:
                archive.writestr(f'JetBrainsMonoNerdFont-{weight}.ttf', weight.encode())
            archive.writestr('JetBrainsMonoNerdFontMono-Regular.ttf', b'other family')
            archive.writestr('README.md', b'not a font')
            if extra:
                archive.writestr(extra, b'escape')
        self.env['FONT_ARCHIVE'] = str(path)
        self.env['FONT_DIGEST'] = hashlib.sha256(path.read_bytes()).hexdigest()
        return path

    def expand(self):
        return self.run_ps("Expand-BootstrapFontArchive -ArchivePath $env:FONT_ARCHIVE -Sha256 $env:FONT_DIGEST -Destination (Join-Path $env:FONT_TEST_ROOT 'output')")

    def test_status_reports_drift_without_a_raw_registry_error(self):
        # Regression (2026-10-20): PowerShell 7 does not honor
        # -ErrorAction SilentlyContinue on this registry cmdlet, so a previous
        # interrupted installation (files present, registration missing) made
        # -Status die on the provider error instead of the controlled message.
        directory = self.root / 'local/Microsoft/Windows/Fonts/bootstrap-nerd-fonts-v3.5.1'
        directory.mkdir(parents=True)
        files = []
        for weight in FONTS:
            (directory / f'JetBrainsMonoNerdFont-{weight}.ttf').write_bytes(weight.encode())
            files.append({'name': f'JetBrainsMonoNerdFont-{weight}.ttf',
                          'registryName': f'JetBrainsMonoNerdFont-{weight} (TrueType)',
                          'sha256': hashlib.sha256(weight.encode()).hexdigest()})
        (directory / 'bootstrap-fonts.json').write_text(
            json.dumps({'version': 'v3.5.1', 'files': files}), encoding='utf-8')
        result = self.run_ps("Install-BootstrapUserFont -Status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('missing or has drifted', result.stderr)
        self.assertNotIn('does not exist at path', result.stderr)

    def test_archive_installs_only_requested_family_and_is_idempotent(self):
        self.archive()
        result = self.expand()
        self.assertEqual(result.returncode, 0, result.stderr)
        files = {p.name:p for p in (self.root / 'output').iterdir()}
        self.assertEqual(set(files), {f'JetBrainsMonoNerdFont-{weight}.ttf' for weight in FONTS})
        stamp = {name:p.stat().st_mtime_ns for name,p in files.items()}
        self.assertEqual(self.expand().returncode, 0)
        self.assertEqual(stamp, {name:p.stat().st_mtime_ns for name,p in files.items()})

    def test_bad_checksum_fails_before_any_destination_writes(self):
        self.archive()
        self.env['FONT_DIGEST'] = '0' * 64
        self.assertNotEqual(self.expand().returncode, 0)
        self.assertFalse((self.root / 'output').exists())

    def test_traversal_archive_fails_before_any_destination_writes(self):
        self.archive('../JetBrainsMonoNerdFont-Regular.ttf')
        self.assertNotEqual(self.expand().returncode, 0)
        self.assertFalse((self.root / 'output').exists())

    def test_missing_weight_fails_without_partial_installation(self):
        self.archive()
        path = self.root / 'font.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('JetBrainsMonoNerdFont-Regular.ttf', b'regular')
        self.env['FONT_DIGEST'] = hashlib.sha256(path.read_bytes()).hexdigest()
        result = self.expand()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('missing', result.stderr.lower())
        self.assertFalse((self.root / 'output').exists())

    def test_dry_run_and_missing_status_never_create_files(self):
        result = self.run_ps('Install-BootstrapUserFont -DryRun')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotEqual(self.run_ps('Install-BootstrapUserFont -Status').returncode, 0)
        self.assertEqual(list(self.root.iterdir()), [])

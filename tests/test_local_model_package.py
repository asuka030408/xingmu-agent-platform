"""Portable paths and checksum-verified model distribution; no GPU/network needed."""
import hashlib
import json
import ssl
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'local_ai'))
from download_adapter import install
from bridge_client import bridge_command
from local_model import BASE_MODEL, BASE_REVISION, chat_messages


class PublishedAdapterTests(unittest.TestCase):
    def archive(self, root, files=None):
        files = files or {'adapter_model.safetensors': b'test fixture only', 'adapter_config.json': b'{}'}
        path = root / 'fixture.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            for name, content in files.items():
                archive.writestr(name, content)
        manifest = {'archive_bytes': path.stat().st_size,
                    'archive_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                    'files_sha256': {name: hashlib.sha256(content).hexdigest() for name, content in files.items()}}
        return path, manifest

    def test_download_and_idempotent_verified_install(self):
        with tempfile.TemporaryDirectory(prefix='xingmu-adapter-test-') as folder:
            root = Path(folder);archive, manifest = self.archive(root)
            target = root / 'model with spaces'
            self.assertEqual(install(archive.as_uri(), target, manifest), target)
            self.assertEqual(install(archive.as_uri(), target, manifest), target)
            self.assertEqual((target / 'adapter_config.json').read_bytes(), b'{}')

    def test_archive_checksum_mismatch_never_installs(self):
        with tempfile.TemporaryDirectory(prefix='xingmu-adapter-test-') as folder:
            root = Path(folder);archive, manifest = self.archive(root)
            manifest['archive_sha256'] = '0' * 64
            with self.assertRaises(RuntimeError):
                install(archive.as_uri(), root / 'model', manifest)
            self.assertFalse((root / 'model').exists())

    def test_existing_user_files_are_not_overwritten(self):
        with tempfile.TemporaryDirectory(prefix='xingmu-adapter-test-') as folder:
            root = Path(folder);archive, manifest = self.archive(root)
            target = root / 'model';target.mkdir()
            (target / 'notes.txt').write_text('keep me')
            with self.assertRaises(RuntimeError):
                install(archive.as_uri(), target, manifest)
            self.assertEqual((target / 'notes.txt').read_text(), 'keep me')

    def test_zip_traversal_is_rejected_even_with_matching_checksum(self):
        with tempfile.TemporaryDirectory(prefix='xingmu-adapter-test-') as folder:
            root = Path(folder)
            archive, manifest = self.archive(root, {'../outside.txt': b'not allowed'})
            with self.assertRaises(RuntimeError):
                install(archive.as_uri(), root / 'model', manifest)
            self.assertFalse((root / 'outside.txt').exists())

    def test_bridge_resolves_relocated_project_and_interpreter(self):
        with tempfile.TemporaryDirectory(prefix='xingmu-path-test-') as folder:
            root = Path(folder) / 'another project' / 'local_ai';root.mkdir(parents=True)
            with patch.dict('os.environ', {'XINGMU_TOOL_PYTHON': sys.executable}):
                command = bridge_command(root)
            self.assertEqual(command, [sys.executable, str(root / 'bridge_windows.py')])

    def test_function_history_preserves_structured_tool_arguments(self):
        call = {'name': 'get_inventory', 'arguments': {'city': '上海'}}
        messages = chat_messages([{'role': 'function', 'content': json.dumps(call)},
                                  {'role': 'observation', 'content': '{"data": []}'}], 'system')
        self.assertEqual(messages[1]['tool_calls'][0]['function'], call)
        self.assertEqual(messages[2], {'role': 'tool', 'content': '{"data": []}'})

    def test_published_manifest_pins_the_base_revision(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / 'local_ai/model_manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['base_model'], BASE_MODEL)
        self.assertEqual(manifest['base_revision'], BASE_REVISION)
        self.assertIn('/releases/download/v0.2.1/', manifest['download_url'])

    def test_windows_certificate_fallback_keeps_tls_and_checksum_checks(self):
        with tempfile.TemporaryDirectory(prefix='xingmu-adapter-test-') as folder:
            root=Path(folder);archive,manifest=self.archive(root)
            def system_download(command,**kwargs):
                Path(command[command.index('--output')+1]).write_bytes(archive.read_bytes())
            with patch('download_adapter.urlopen',side_effect=URLError(ssl.SSLCertVerificationError('missing issuer'))), \
                 patch('download_adapter.platform.system',return_value='Windows'), \
                 patch('download_adapter.shutil.which',return_value='curl.exe'), \
                 patch('download_adapter.subprocess.run',side_effect=system_download) as run:
                install('https://example.test/adapter.zip',root/'model',manifest)
            command=run.call_args.args[0]
            self.assertIn('=https',command);self.assertNotIn('--insecure',command);self.assertNotIn('-k',command)

    def test_unrelated_network_errors_do_not_use_certificate_fallback(self):
        with tempfile.TemporaryDirectory(prefix='xingmu-adapter-test-') as folder:
            root=Path(folder);_,manifest=self.archive(root)
            with patch('download_adapter.urlopen',side_effect=URLError(TimeoutError('timeout'))), \
                 patch('download_adapter.subprocess.run') as run:
                with self.assertRaises(URLError):
                    install('https://example.test/adapter.zip',root/'model',manifest)
                run.assert_not_called()


if __name__ == '__main__':
    unittest.main(verbosity=2)

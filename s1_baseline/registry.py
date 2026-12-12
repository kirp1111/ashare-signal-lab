"""Verify exact prompt/config bytes and original historical source snapshots."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root=ROOT):
    registry = json.loads((root / 'prompts/registry.json').read_text(encoding='utf-8'))
    checked = []
    for version in registry['versions']:
        if version['strategy'] != 'S1':
            continue
        directory = root / version['directory']
        metadata = json.loads((directory / 'metadata.json').read_text(encoding='utf-8'))
        for filename, field in [('prompt.enc', 'ciphertext_sha256'), ('parameters.json', 'parameters_sha256')]:
            actual = digest(directory / filename)
            if actual != version[field] or actual != metadata[field]:
                raise ValueError(f'Frozen version content changed: {version["version"]}/{filename}')
            checked.append(str((directory / filename).relative_to(root)))
    for manifest_path in (root / 'archives/s1').glob('*/manifest.json'):
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        for entry in manifest['files']:
            path = manifest_path.parent / entry['path']
            if digest(path) != entry['sha256']:
                raise ValueError(f'Historical source changed: {path.name}')
            checked.append(str(path.relative_to(root)))
    return {'baseline_version': registry['baseline_version'],
            'current_prompt_version': registry.get('current_prompt_version',registry['baseline_version']),
            'files_verified': len(checked), 'files': checked}

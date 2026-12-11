"""Select a revision pair for the bounded native startup workflow."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

MANIFEST = 'tests/native_startup_comparison.json'
FIXTURES = ('absent', 'custom-theme')


def targets(root, event, baseline, candidate, fixture):
    root = Path(root)
    if event == 'pull_request':
        # The checkout is the PR merge commit. Compare with its first parent
        # so an already merged historical comparison never overrides a new PR.
        diff = subprocess.run(['git', '-C', str(root), 'diff', '--quiet',
                               'HEAD^1', 'HEAD', '--', MANIFEST], check=False)
        if diff.returncode not in (0, 1):
            raise ValueError('cannot inspect comparison manifest change')
        if diff.returncode == 1:
            data = json.loads((root / MANIFEST).read_text(encoding='utf-8'))
            if (type(data) is not dict or set(data) != {'baseline', 'candidate', 'settings_fixture', 'reason'}
                    or not isinstance(data['reason'], str) or not data['reason'].strip()):
                raise ValueError('invalid comparison manifest')
            baseline, candidate, fixture = (data['baseline'], data['candidate'], data['settings_fixture'])
            if any(not isinstance(ref, str) or not re.fullmatch(r'[0-9a-f]{40}', ref)
                   for ref in (baseline, candidate)):
                raise ValueError('manifest revisions must be full commit SHAs')
    if (fixture not in FIXTURES or baseline == candidate
            or any(not isinstance(ref, str) or not ref or '\n' in ref or '\r' in ref
                   for ref in (baseline, candidate))):
        raise ValueError('invalid comparison targets')
    return dict(baseline=baseline, candidate=candidate, settings_fixture=fixture)


def main():
    chosen = targets(sys.argv[1], os.environ['EVENT_NAME'], os.environ['DEFAULT_BASELINE'],
                     os.environ['DEFAULT_CANDIDATE'], os.environ['SETTINGS_FIXTURE'])
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        for key, value in chosen.items():
            print(f'{key}={value}', file=output)


if __name__ == '__main__':
    main()

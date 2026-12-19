# Shared file of the UT AI toolkits: one copy serves several games. Change it in the toolkit core, then sync.
r"""PR guard: stop a pull request that would do damage before it is merged. Run by .github/workflows/pr-guard.yml
on every pull request, or by hand before opening one:

  python tools\pr_guard.py [--base origin/main] [--allow-deletions]

Fails (exit 1) when the branch
  * is behind its base: the base got commits the branch does not have. Merging such a branch is how one session's
    work silently undoes another's in a shared checkout. Fix: merge or rebase the base into the branch first.
  * deletes many files (more than --max-deletions, default 20): usually a bad merge or a stray cleanup. If it is
    meant, run with --allow-deletions (in GitHub: give the PR the label "allow-deletions").
  * adds game files (packages, maps, textures, sounds, meshes, demos, exports such as .gltf/.bin): the toolkits
    never ship game content. Built packages of the toolkit itself are allowed by toolkit.json "guardAllow" (globs).
Notes (no failure): shared files the branch changes (first line "Shared file of the UT AI toolkits"): such a change
belongs in the toolkit core, then sync.py; the note is a reminder to check it came from there.
"""
import argparse, fnmatch, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARKER = 'Shared file of the UT AI toolkits'
GAME_EXT = ('.u', '.utx', '.uax', '.umx', '.unr', '.ut2', '.ut3', '.ukx', '.usx', '.upk', '.uasset', '.umap', '.pak',
            '.utoc', '.ucas', '.dem', '.demo4', '.gltf', '.glb', '.bin', '.psk', '.psa', '.fbx', '.wav', '.ogg', '.mp3')


def git(*args):
    r = subprocess.run(['git', '-C', ROOT, *args], capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode:
        raise SystemExit(f'git {" ".join(args)} failed: {r.stderr.strip()}')
    return r.stdout


def allow_globs():
    p = os.path.join(ROOT, 'toolkit.json')
    if not os.path.exists(p):
        return []
    with open(p, encoding='utf-8-sig') as f:
        return json.load(f).get('guardAllow', [])


def check(base, head='HEAD', max_deletions=20, allow_deletions=False):
    """(failures, notes) as lists of readable lines."""
    fails, notes = [], []
    behind = int(git('rev-list', '--count', f'{head}..{base}').strip() or 0)
    if behind and not git('rev-list', f'{base}..{head}').strip():
        notes.append(f'nothing left to merge: {base} already contains this branch (merged while this check was starting)')
        return fails, notes
    if behind:
        fails.append(f'the branch is {behind} commit(s) behind {base}: merge or rebase {base} into it first')
    rows = [l.split('\t') for l in git('diff', '--name-status', '--no-renames', f'{base}...{head}').splitlines() if l]
    deleted = [r[1] for r in rows if r[0] == 'D']
    added = [r[1] for r in rows if r[0] == 'A']
    changed = [r[1] for r in rows if r[0] in ('A', 'M')]
    if len(deleted) > max_deletions and not allow_deletions:
        fails.append(f'{len(deleted)} files deleted (more than {max_deletions}), e.g. {", ".join(deleted[:5])}; '
                     'if that is meant: --allow-deletions (label "allow-deletions" on the PR)')
    allow = allow_globs()
    game = [f for f in added if f.lower().endswith(GAME_EXT) and not any(fnmatch.fnmatch(f, g) for g in allow)]
    if game:
        fails.append(f'adds game files (never commit game content or exports of it): {", ".join(game[:8])}')
    shared = []
    for f in changed:
        p = os.path.join(ROOT, *f.split('/'))
        try:
            with open(p, encoding='utf-8', errors='replace') as fh:
                if MARKER in fh.readline():
                    shared.append(f)
        except OSError:
            pass
    if shared:
        notes.append(f'changes shared files ({", ".join(shared[:8])}{" ..." if len(shared) > 8 else ""}): make sure '
                     'they came from the toolkit core (sync.py), or the next sync overwrites them')
    return fails, notes


def main(argv=None):
    ap = argparse.ArgumentParser(description='Check a branch before it is merged.')
    ap.add_argument('--base', default='origin/main')
    ap.add_argument('--head', default='HEAD')
    ap.add_argument('--max-deletions', type=int, default=20)
    ap.add_argument('--allow-deletions', action='store_true')
    a = ap.parse_args(argv)
    fails, notes = check(a.base, a.head, a.max_deletions,
                         a.allow_deletions or os.environ.get('PR_GUARD_ALLOW_DELETIONS') == '1')
    for n in notes:
        print('note:', n)
    for f in fails:
        print('FAIL:', f)
    print('pr_guard: ' + ('blocked' if fails else 'OK'))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())

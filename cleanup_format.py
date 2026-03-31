#!/usr/bin/env python3
"""
Clean up orphaned 'format = N' properties left on TileMapLayer nodes
after the Godot 3→4 conversion.

TileMapLayer doesn't have a 'format' property — these are leftover
from the old TileMap node and are silently ignored by Godot 4.

Usage:
    python3 cleanup_format.py <scene.tscn> [--dry-run]
    python3 cleanup_format.py --all [--dir path/to/areas] [--dry-run]
"""

import re
import sys
import os
import glob
import argparse


def cleanup_scene(filepath, dry_run=False):
    """Remove orphaned format= lines from a scene file."""
    with open(filepath, 'r') as f:
        content = f.read()

    matches = list(re.finditer(r'^format = \d+\s*\n', content, re.MULTILINE))
    if not matches:
        return 0

    print(f'  {len(matches)} orphaned format= lines')

    if not dry_run:
        new_content = re.sub(r'^format = \d+\s*\n', '', content, flags=re.MULTILINE)
        backup = filepath + '.pre_cleanup.bak'
        if not os.path.exists(backup):
            with open(backup, 'w') as f:
                f.write(content)
        with open(filepath, 'w') as f:
            f.write(new_content)
        print(f'  Written: {filepath}')
    else:
        print(f'  DRY RUN: would remove {len(matches)} lines')

    return len(matches)


def main():
    parser = argparse.ArgumentParser(description='Clean orphaned format= properties')
    parser.add_argument('files', nargs='*')
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--dir', default='.')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()

    if args.all:
        files = sorted(glob.glob(os.path.join(args.dir, '*.tscn')))
    else:
        files = args.files

    if not files:
        parser.print_help()
        sys.exit(1)

    total = 0
    for f in files:
        print(f'\n{f}:')
        total += cleanup_scene(f, args.dry_run)

    print(f'\n=== TOTAL: {total} orphaned format= lines removed ===')


if __name__ == '__main__':
    main()

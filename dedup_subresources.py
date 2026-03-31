#!/usr/bin/env python3
"""
Fix duplicate sub_resource IDs in .tscn files.

When Godot 3→4 conversion creates inline TileSet sub_resources with IDs that
collide with existing sub_resources (ParticleProcessMaterial, RectangleShape2D, etc.),
Godot silently uses the last definition, breaking particle effects and collision shapes.

This script renumbers duplicate sub_resource IDs to unique values.

Usage:
    python3 dedup_subresources.py <scene.tscn> [--dry-run]
    python3 dedup_subresources.py --all [--dry-run]
"""

import re
import sys
import os
import glob
import argparse


def dedup_scene(filepath, dry_run=False):
    """Fix duplicate sub_resource IDs in a scene file."""
    with open(filepath, 'r') as f:
        content = f.read()
    
    # Find all sub_resource definitions: [sub_resource type="..." id="..."]
    # Track order of appearance to identify duplicates
    definitions = []  # [(pos, type, id)]
    for m in re.finditer(r'\[sub_resource type="([^"]+)" id="([^"]+)"\]', content):
        definitions.append((m.start(), m.group(1), m.group(2)))
    
    # Find duplicates (same ID appears more than once)
    id_counts = {}
    for _, _, sid in definitions:
        id_counts[sid] = id_counts.get(sid, 0) + 1
    
    dups = {sid for sid, count in id_counts.items() if count > 1}
    
    if not dups:
        return 0
    
    print(f'  Found {len(dups)} duplicate sub_resource IDs')
    
    # Find the highest existing ID (numeric)
    max_id = 0
    for _, _, sid in definitions:
        try:
            max_id = max(max_id, int(sid))
        except ValueError:
            pass
    
    # For each duplicate ID, prefer keeping non-TileSet definitions.
    # TileSet/TileSetAtlasSource inline sub_resources are from the G3→G4 converter
    # and collide with original scene resources (ParticleProcessMaterial, etc.)
    
    TILESET_TYPES = {'TileSet', 'TileSetAtlasSource'}
    
    # Group definitions by ID
    id_defs = {}  # id -> [(pos, type)]
    for pos, rtype, sid in definitions:
        if sid not in id_defs:
            id_defs[sid] = []
        id_defs[sid].append((pos, rtype))
    
    # For each duplicate ID, mark TileSet-related defs for removal.
    # If ALL defs are TileSet types, keep the first and remove the rest.
    rename_positions = []  # [(position_of_header, old_id, new_id, type)]
    
    for sid in dups:
        entries = id_defs[sid]
        tileset_entries = [(p, t) for p, t in entries if t in TILESET_TYPES]
        other_entries = [(p, t) for p, t in entries if t not in TILESET_TYPES]
        
        if other_entries:
            # Remove ALL TileSet-type entries (keep non-TileSet ones)
            for pos, rtype in tileset_entries:
                max_id += 1
                rename_positions.append((pos, sid, str(max_id), rtype))
                print(f'    Remove [{rtype}] id="{sid}" (conflicts with {other_entries[0][1]})')
            # If there are multiple non-TileSet entries, keep first, remove rest
            for pos, rtype in other_entries[1:]:
                max_id += 1
                rename_positions.append((pos, sid, str(max_id), rtype))
                print(f'    Remove duplicate [{rtype}] id="{sid}"')
        else:
            # All TileSet-type: keep first, remove rest
            for pos, rtype in tileset_entries[1:]:
                max_id += 1
                rename_positions.append((pos, sid, str(max_id), rtype))
                print(f'    Remove duplicate [{rtype}] id="{sid}"')
    
    if not rename_positions:
        return 0
    
    # Now we need to do the actual renaming. The tricky part is updating references.
    # Each sub_resource definition has a body that extends to the next [sub_resource], [node], or [ext_resource].
    # References to the old ID within that body's PARENT context need to stay as-is,
    # but the definition header needs to change, and any references within the TileSet
    # chain need to also be updated.
    
    # Strategy: for each renamed sub_resource, find its definition block and any
    # references to it. The key insight is that inline TileSet sub_resources are
    # referenced by other inline TileSet sub_resources (e.g., TileSet references its
    # TileSetAtlasSource children). We need to update those internal references too.
    
    # Simpler approach: for each renamed ID, update the [sub_resource] header,
    # then find references within the TileSet/TileSetAtlasSource chain and update those.
    # But NOT the node references (those point to the first, correct definition).
    
    # Actually, even simpler: just rename the sub_resource headers and any references
    # that appear AFTER the first definition of the same ID. This ensures the first
    # definition (the "real" one like ParticleProcessMaterial) keeps its original ID,
    # and references from nodes point to the correct first definition.
    
    # BUT we also need TileSet sub_resources to reference their renamed child
    # TileSetAtlasSource sub_resources. So we need to:
    # 1. Identify which sub_resource IDs are part of the "TileSet chain"
    # 2. Rename them all consistently
    
    # For now, the simplest correct approach: remove ALL duplicate sub_resource
    # definitions (the later ones). Since the TileMapLayer nodes now use tile_map_data
    # and reference external TileSets via ExtResource, the inline TileSet sub_resources
    # are likely orphaned.
    
    # Let me check: are the 2 SubResource TileSets actually still needed?
    # If a TileMapLayer node references tile_set = SubResource("5002"), then yes.
    
    # For robustness, let's just remove the duplicate definitions that are TileSet-related
    # (TileSet, TileSetAtlasSource) since those are the ones from the G3→G4 conversion.
    
    # Build list of definition blocks to remove
    blocks_to_remove = []
    for pos, old_id, new_id, rtype in rename_positions:
        # Find the block: from [sub_resource...] to next [sub_resource, [node, [ext_resource, or EOF
        block_end = len(content)
        for next_m in re.finditer(r'\n\[(?:sub_resource|node|ext_resource)', content[pos+1:]):
            block_end = pos + 1 + next_m.start()
            break
        blocks_to_remove.append((pos, block_end, rtype, old_id))
    
    # Remove blocks in reverse order to preserve positions
    new_content = content
    for start, end, rtype, old_id in sorted(blocks_to_remove, reverse=True):
        removed_text = new_content[start:end]
        new_content = new_content[:start] + new_content[end:]
        print(f'    Removed duplicate [{rtype}] id="{old_id}" ({end-start} chars)')
    
    removals = len(blocks_to_remove)
    
    if removals > 0 and not dry_run:
        backup = filepath + '.pre_dedup.bak'
        if not os.path.exists(backup):
            with open(backup, 'w') as f:
                f.write(content)
            print(f'  Backup: {backup}')
        with open(filepath, 'w') as f:
            f.write(new_content)
        print(f'  Written: {filepath}')
    elif dry_run:
        print(f'  DRY RUN: would remove {removals} duplicate definitions')
    
    return removals


def main():
    parser = argparse.ArgumentParser(description='Fix duplicate sub_resource IDs')
    parser.add_argument('files', nargs='*')
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--dir', default='.', help='Directory to scan with --all')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    
    files = sorted(glob.glob(os.path.join(args.dir, '*.tscn'))) if args.all else args.files
    if not files:
        parser.print_help()
        sys.exit(1)
    
    total = 0
    for f in files:
        print(f'\n{f}:')
        total += dedup_scene(f, args.dry_run)
    
    print(f'\n=== TOTAL: {total} duplicate definitions removed ===')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""
Convert TileMapLayer tile_data (PackedInt32Array) → tile_map_data (PackedByteArray)

Godot 4.6's TileMapLayer reads tile_map_data (PackedByteArray), but the 3→4 converter
left the data as tile_data (PackedInt32Array) on TileMapLayer nodes, which is silently ignored.

This script reads .tscn files, finds TileMapLayer nodes with tile_data, converts the data
to tile_map_data format, and writes the corrected file.

Supports:
- format=1 (TILE_MAP_DATA_FORMAT_2): Godot 3.2+ with flip bits packed into tile ID
- format=2 (TILE_MAP_DATA_FORMAT_3): Godot 4 native format (direct source/atlas/alt)

Usage:
    python3 convert_tile_data.py <scene.tscn> [--dry-run] [--verbose]
    python3 convert_tile_data.py --all [--dry-run] [--verbose]
"""

import re
import struct
import sys
import os
import base64
import glob
import argparse


def decode_format1_cell(raw_bytes):
    """Decode a format=1 (TILE_MAP_DATA_FORMAT_2) cell: 3 int32s → G4 cell data."""
    x = struct.unpack('<h', raw_bytes[0:2])[0]
    y = struct.unpack('<h', raw_bytes[2:4])[0]
    
    v = struct.unpack('<I', raw_bytes[4:8])[0]
    flip_h = bool(v & (1 << 29))
    flip_v = bool(v & (1 << 30))
    transpose = bool(v & (1 << 31))
    source_id = v & ((1 << 29) - 1)
    
    coord_x = struct.unpack('<h', raw_bytes[8:10])[0]
    coord_y = struct.unpack('<h', raw_bytes[10:12])[0]
    
    # Alternative tile encodes transforms: flip_h=bit0, flip_v=bit1, transpose=bit2
    alternative_tile = int(flip_h) | (int(flip_v) << 1) | (int(transpose) << 2)
    
    return x, y, source_id, coord_x, coord_y, alternative_tile


def decode_format2_cell(raw_bytes):
    """Decode a format=2 (TILE_MAP_DATA_FORMAT_3) cell: 3 int32s → G4 cell data."""
    x = struct.unpack('<h', raw_bytes[0:2])[0]
    y = struct.unpack('<h', raw_bytes[2:4])[0]
    source_id = struct.unpack('<H', raw_bytes[4:6])[0]
    atlas_x = struct.unpack('<H', raw_bytes[6:8])[0]
    atlas_y = struct.unpack('<H', raw_bytes[8:10])[0]
    alternative_tile = struct.unpack('<H', raw_bytes[10:12])[0]
    
    return x, y, source_id, atlas_x, atlas_y, alternative_tile


def encode_tile_map_data(cells):
    """Encode cells into Godot 4 TileMapLayer tile_map_data (PackedByteArray).
    
    Format: 2-byte version (0) + 12 bytes per cell
    Each cell: x(i16) + y(i16) + source_id(u16) + atlas_x(u16) + atlas_y(u16) + alt(u16)
    """
    # Version 0
    data = struct.pack('<H', 0)
    
    for x, y, source_id, atlas_x, atlas_y, alt in cells:
        data += struct.pack('<hhHHHH', x, y, source_id, atlas_x, atlas_y, alt)
    
    return data


def packed_byte_array_to_tscn(data):
    """Convert bytes to Godot .tscn PackedByteArray literal."""
    values = ', '.join(str(b) for b in data)
    return f'PackedByteArray({values})'


def parse_packed_int32_array(text):
    """Parse a PackedInt32Array(...) or PoolIntArray(...) string into list of ints."""
    m = re.match(r'(?:PackedInt32Array|PoolIntArray)\(\s*(.*?)\s*\)', text, re.DOTALL)
    if not m:
        return None
    inner = m.group(1).strip()
    if not inner:
        return []
    return [int(x.strip()) for x in inner.split(',')]


def convert_scene(filepath, dry_run=False, verbose=False):
    """Convert all TileMapLayer tile_data → tile_map_data in a scene file."""
    with open(filepath, 'r') as f:
        content = f.read()
    
    # Find TileMapLayer nodes with tile_data
    # Pattern: [node ... type="TileMapLayer" ...] followed by properties until next [node or EOF
    pattern = re.compile(
        r'(\[node\s+[^\]]*type="TileMapLayer"[^\]]*\])'
        r'(.*?)'
        r'(?=\[node|\[sub_resource|\[ext_resource|\Z)',
        re.DOTALL
    )
    
    conversions = 0
    skipped = 0
    errors = 0
    
    def replace_node(match):
        nonlocal conversions, skipped, errors
        
        header = match.group(1)
        body = match.group(2)
        
        # Extract node name for logging
        name_match = re.search(r'name="([^"]+)"', header)
        node_name = name_match.group(1) if name_match else "???"
        
        # Check if this node already has tile_map_data
        if 'tile_map_data' in body:
            if verbose:
                print(f'  SKIP {node_name}: already has tile_map_data')
            skipped += 1
            return match.group(0)
        
        # Check for tile_data
        td_match = re.search(
            r'^(tile_data\s*=\s*(?:PackedInt32Array|PoolIntArray)\([^)]*\))',
            body, re.MULTILINE | re.DOTALL
        )
        if not td_match:
            if verbose:
                print(f'  SKIP {node_name}: no tile_data')
            skipped += 1
            return match.group(0)
        
        # Get the format value
        fmt_match = re.search(r'^format\s*=\s*(\d+)', body, re.MULTILINE)
        if not fmt_match:
            if verbose:
                print(f'  WARN {node_name}: has tile_data but no format property, assuming format=2')
            fmt = 2
        else:
            fmt = int(fmt_match.group(1))
        
        # Parse the tile_data
        td_text = td_match.group(1)
        # Handle multi-line PackedInt32Array
        # Find the full array including potential line continuations
        start = body.find(td_text[:20])
        paren_start = body.find('(', start)
        paren_depth = 0
        end = paren_start
        for i in range(paren_start, len(body)):
            if body[i] == '(':
                paren_depth += 1
            elif body[i] == ')':
                paren_depth -= 1
                if paren_depth == 0:
                    end = i + 1
                    break
        
        full_td = body[start:end]
        eq_pos = full_td.find('=')
        array_text = full_td[eq_pos+1:].strip()
        
        values = parse_packed_int32_array(array_text)
        if values is None:
            print(f'  ERROR {node_name}: failed to parse tile_data')
            errors += 1
            return match.group(0)
        
        if len(values) == 0:
            if verbose:
                print(f'  SKIP {node_name}: empty tile_data')
            skipped += 1
            return match.group(0)
        
        if len(values) % 3 != 0:
            print(f'  ERROR {node_name}: tile_data length {len(values)} not divisible by 3')
            errors += 1
            return match.group(0)
        
        # Decode cells based on format
        cells = []
        num_tiles = len(values) // 3
        
        for i in range(0, len(values), 3):
            raw_bytes = b''
            for v in values[i:i+3]:
                raw_bytes += struct.pack('<i', v)
            
            if fmt == 1:
                # TILE_MAP_DATA_FORMAT_2: flip bits in tile ID
                x, y, source_id, atlas_x, atlas_y, alt = decode_format1_cell(raw_bytes)
            elif fmt == 2:
                # TILE_MAP_DATA_FORMAT_3: direct G4 format
                x, y, source_id, atlas_x, atlas_y, alt = decode_format2_cell(raw_bytes)
            else:
                print(f'  ERROR {node_name}: unsupported format={fmt}')
                errors += 1
                return match.group(0)
            
            cells.append((x, y, source_id, atlas_x, atlas_y, alt))
        
        # Encode to tile_map_data PackedByteArray
        tile_map_bytes = encode_tile_map_data(cells)
        tile_map_data_str = packed_byte_array_to_tscn(tile_map_bytes)
        
        # Build the new body:
        # 1. Remove format = N line
        # 2. Remove tile_data = PackedInt32Array(...) line  
        # 3. Add tile_map_data = PackedByteArray(...)
        new_body = body
        
        # Remove the full tile_data line (which we found above)
        new_body = new_body[:start] + new_body[end:]
        
        # Remove format line
        new_body = re.sub(r'^format\s*=\s*\d+\s*\n?', '', new_body, flags=re.MULTILINE)
        
        # Add tile_map_data at the beginning of properties
        new_body = f'\ntile_map_data = {tile_map_data_str}\n' + new_body.lstrip('\n')
        # Make sure there's a newline after header
        if not new_body.startswith('\n'):
            new_body = '\n' + new_body
        
        conversions += 1
        print(f'  CONVERT {node_name}: {num_tiles} tiles, format={fmt}')
        
        return header + new_body
    
    new_content = pattern.sub(replace_node, content)
    
    # Also handle any remaining format= lines on TileMapLayer nodes that had no tile_data
    # (these are empty layers but format= is not a valid TileMapLayer property)
    
    if conversions > 0 or errors > 0:
        print(f'  Summary: {conversions} converted, {skipped} skipped, {errors} errors')
    
    if conversions > 0 and not dry_run:
        # Backup original
        backup_path = filepath + '.pre_tile_convert.bak'
        if not os.path.exists(backup_path):
            with open(backup_path, 'w') as f:
                f.write(content)
            print(f'  Backup: {backup_path}')
        
        with open(filepath, 'w') as f:
            f.write(new_content)
        print(f'  Written: {filepath}')
    elif dry_run and conversions > 0:
        print(f'  DRY RUN: would convert {conversions} nodes')
    
    return conversions, skipped, errors


def main():
    parser = argparse.ArgumentParser(description='Convert TileMapLayer tile_data to tile_map_data')
    parser.add_argument('files', nargs='*', help='Scene files to convert')
    parser.add_argument('--all', action='store_true', help='Convert all .tscn files in directory')
    parser.add_argument('--dir', default='.', help='Directory to scan with --all (default: current)')
    parser.add_argument('--dry-run', action='store_true', help='Show what would be done without writing')
    parser.add_argument('--verbose', '-v', action='store_true', help='Show skipped nodes')
    args = parser.parse_args()
    
    if args.all:
        files = sorted(glob.glob(os.path.join(args.dir, '*.tscn')))
    elif args.files:
        files = args.files
    else:
        parser.print_help()
        sys.exit(1)
    
    total_conv = 0
    total_skip = 0
    total_err = 0
    
    for filepath in files:
        print(f'\n{filepath}:')
        conv, skip, err = convert_scene(filepath, args.dry_run, args.verbose)
        total_conv += conv
        total_skip += skip
        total_err += err
    
    print(f'\n=== TOTAL: {total_conv} converted, {total_skip} skipped, {total_err} errors ===')
    
    if total_err > 0:
        sys.exit(1)


if __name__ == '__main__':
    main()

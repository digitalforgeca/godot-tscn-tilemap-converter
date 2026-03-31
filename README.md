# Godot TileMap → TileMapLayer Data Converter

Fixes the silent data loss when Godot's built-in 3→4 converter migrates TileMap nodes to TileMapLayer nodes **without converting the tile data format**.

## The Problem

When Godot converts a Godot 3.x project to Godot 4.x, it changes `TileMap` nodes to `TileMapLayer` nodes. However, it leaves the tile data as `tile_data = PackedInt32Array(...)` — a format that **TileMapLayer silently ignores**. TileMapLayer expects `tile_map_data = PackedByteArray(...)`.

The result: your scenes load without errors, but **all tiles are invisible**. The data is still in your `.tscn` files — it's just being ignored.

This tool reads the old `tile_data` format and writes the correct `tile_map_data` format that TileMapLayer actually reads.

## What It Fixes

1. **Tile data format conversion** — `tile_data` (PackedInt32Array) → `tile_map_data` (PackedByteArray)
2. **Flip bit handling** — Godot 3 packed flip_h/flip_v/transpose into bits 29-31 of the tile ID. This tool unpacks them into the `alternative_tile` field that Godot 4 expects (matching TileSet alternative tile IDs 1-7)
3. **SubResource ID deduplication** — The converter sometimes creates inline TileSet sub_resources with IDs that collide with existing particle materials, collision shapes, etc. This tool removes the orphaned duplicates
4. **Orphaned property cleanup** — Removes leftover `format = N` lines that TileMapLayer doesn't recognize

## Supported Formats

- **Format 1** (Godot 3.x) — 3 ints per tile: `[cell_v2i, tile_id_with_flip_bits, autotile_coord]`
- **Format 2** (Godot 4.x native) — 3 ints per tile: `[cell_v2i, source_id|flags, atlas_x|atlas_y|alt]`

## Usage

### Convert all scenes in a directory:

```bash
python3 converter.py --all [--dir path/to/areas]
```

### Convert a single scene:

```bash
python3 converter.py path/to/scene.tscn
```

### Fix SubResource ID collisions:

```bash
python3 dedup_subresources.py --all [--dir path/to/areas]
```

### Dry run (preview without modifying):

```bash
python3 converter.py --all --dry-run
python3 dedup_subresources.py --all --dry-run
```

### Full migration pipeline:

```bash
# Step 1: Convert tile data
python3 converter.py --all --dir path/to/project/areas

# Step 2: Fix SubResource collisions
python3 dedup_subresources.py --all --dir path/to/project/areas

# Step 3: Clean orphaned format= properties
python3 cleanup_format.py --all --dir path/to/project/areas
```

## How It Works

### Tile Data Encoding (PackedByteArray)

TileMapLayer stores tile data as a PackedByteArray with this layout:

```
[version: u16]  (always 0 for current format)
[cell_0: 12 bytes] [cell_1: 12 bytes] ...

Each cell:
  x:          i16  (signed, cell X coordinate)
  y:          i16  (signed, cell Y coordinate)  
  source_id:  u16  (TileSet source ID)
  atlas_x:    u16  (atlas coordinates X)
  atlas_y:    u16  (atlas coordinates Y)
  alt:        u16  (alternative tile ID: 0=normal, 1=flip_h, 2=flip_v, etc.)
```

### Flip Bit → Alternative Tile Mapping

Godot 3 packed transforms into the tile ID:
- Bit 29: flip_h
- Bit 30: flip_v  
- Bit 31: transpose

Godot 4 uses alternative tile IDs in the TileSet:
- 0: no transform
- 1: flip_h
- 2: flip_v
- 3: flip_h + flip_v
- 4: transpose
- 5: transpose + flip_h
- 6: transpose + flip_v
- 7: transpose + flip_h + flip_v

This tool maps the flip bits to the correct alternative tile ID.

## Requirements

- Python 3.8+
- No external dependencies

## Backups

All tools create `.bak` backup files before modifying any scene. The original data is never lost.

## Tested With

- Godot 4.6.1 (verified against C++ source: `tile_map_layer.cpp` encoding/decoding)
- Scenes migrated from Godot 3.5/3.6 → 4.x
- 2,081 TileMapLayer nodes across 87 scenes, ~500,000+ tiles

## License

MIT License — Digital Forge Studios

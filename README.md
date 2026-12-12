# Schematic MCP

Edit Minecraft Java builds from Codex or Claude Code. The client decides what to change and can check the result with images, block queries and diffs. Each call reopens a named file. A server restart or switching clients loses no saved edits. There is no database, session-specific selection, model API key or Minecraft process.

## Use it

Place a gzip-compressed Sponge v2 or v3 `.schem` in the configured directory. Start a fresh client session in a trusted project. Try this prompt.

> Use the schematic MCP to inspect and render spawn.schem. Find the chests and signs. Dry-run changing oak to spruce and freezing exposed water sources. Keep the original and all block entities. Save a new spawn-winter.schem, validate it, diff it and show the isometric preview.

The result appears in the same directory. To try without a build, pass [courtyard.json](examples/courtyard.json) as the arguments to `create_schematic`, then [winter.json](examples/winter.json) to `apply_operations`. The two demo files target Java 1.20.1. The diff should show 403 changed blocks. If these files already exist, inspect them directly or choose new names in both examples.

To paste a result, copy it to your WorldEdit or FAWE schematics directory. For example, run `//schem load demo-winter` and `//paste` in a test area. A normal paste includes air and may clear existing blocks. Use `//paste -a` to skip air when you want to keep the surroundings, bearing in mind that skipped air cannot remove old blocks.

## Install on another machine

Run from the repository root with [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer. On the shared build host, prefix dependency installs and test commands with `rtk proxy t3-build`.

```sh
uv sync --locked --no-dev
mkdir -p "$HOME/schematics"
server="$(pwd -P)/.venv/bin/schematic-mcp"
codex mcp add schematic -- "$server" --root "$HOME/schematics"
claude mcp add --scope user --transport stdio schematic -- "$server" --root "$HOME/schematics"
```

Register once per client. Keep the installation in a stable location. Both commands install user-level entries. Each client launches its own server over stdio and both can read the same files. Check with `codex mcp get schematic` and `claude mcp get schematic`. Claude Code may report “Not checked” outside a trusted project. In a fresh session, ask the client to call `list_schematics`. On Windows, use the corresponding executable in `.venv\Scripts` and an absolute directory path.

To remove the registrations, use `codex mcp remove schematic` and `claude mcp remove schematic --scope user`. T3 Code environment entries are managed separately.

### Optional stateless HTTP

For clients on one trusted machine, use the following commands instead of the stdio registrations. Run the server in a separate terminal.

```sh
.venv/bin/schematic-mcp --root "$HOME/schematics" --transport streamable-http --port 8765
```

```sh
codex mcp add schematic --url http://127.0.0.1:8765/mcp
claude mcp add --scope user --transport http schematic http://127.0.0.1:8765/mcp
```

HTTP binds to loopback with no authentication. Any local process with access to that port can use the tools. Prefer stdio on shared machines. Do not expose the port publicly. File paths always refer to the **server** machine. Clients receive tool output and PNG images, so only open builds you are comfortable sharing with your model provider.

## Tool reference

All file arguments are plain filenames directly inside `--root`. Coordinates are zero-based local `[x,y,z]` from the minimum corner. Y is up and positive Z is south. A region such as `{"low":[0,1,0],"high":[5,1,5]}` includes both ends, covering a single 6×6 layer. The raw schematic Offset is separate from these coordinates. Every tool is stateless.

| Tool | What it does |
| --- | --- |
| `list_schematics` | Shows the configured directory and available files. |
| `inspect_schematic` | Reports dimensions, raw offset, Minecraft DataVersion, entity counts and a block histogram, optionally restricted to a region. |
| `query_blocks` | Finds coordinates and full states by region, `match` or `block_entities_only`. |
| `render_schematic` | Returns an inline PNG, optionally cropped. Choose `isometric`, `top`, `north`, `south`, `east` or `west`. For a slice, use a one-layer region. |
| `apply_operations` | Runs an ordered batch against `input`. Omit `output` for a dry run, or give a new filename to save. |
| `create_schematic` | Creates an air-filled Sponge v3 build from `size`, numeric `data_version` and optional `offset` and `operations`. |
| `validate_schematic` | Checks compression, NBT framing, dimensions, palette references, block data lengths and block entity positions. Invalid input returns a tool error. |
| `diff_schematics` | Compares block states at identical local coordinates in two equal-sized files. Also flags raw offset and data version changes. Entity, metadata and biome contents are outside the diff. |

Use `start` and `limit` to page long results. For repeated edits, use the previous output as input. Writes require a new name and a filesystem supporting hard links. The server publishes complete files atomically, including when two callers choose the same name. There is no overwrite or delete tool. Symlinks, paths and hidden files are rejected.

### Operations

Each batch contains 1–256 operations. Use `protect` on `apply_operations` to exclude a list of destination regions from every operation. `changed_blocks` counts net differences. Intermediate edits are included in `changes_per_operation`.

- **fill** paints `block` in a region. Options include a `match` filter and `shape` of `box`, `walls`, `shell`, `ellipsoid` or vertical `cylinder`. Use air to carve.
- **replace** changes a list of matching states to `block`. Set `exposed_only` for the highest non-air block in each column. Set `preserve_states` only for compatible blocks. Explicit target properties win.
- **replace_family** swaps Minecraft material prefixes such as `oak` to `spruce`, including stripped variants, keeping properties. This is a name substitution. Check that every resulting type exists for your version.
- **overlay** places `block` one cell above the highest non-air block where the support matches `match`. The destination must fit the region and the original build height. Choose valid support blocks explicitly.
- **copy** snapshots a source `region` and pastes at the new minimum corner `destination`. It can read a separate `source_file` of the same DataVersion. It skips air by default. Optional `mirror` along X or Z precedes clockwise `rotate` by 0, 90, 180 or 270 degrees. Common facing, axis, connection, rotation, stair, door and rail properties transform with the blocks. Test unusual or modded states. Copies exclude entities and biomes, and reject sources containing block entities.

A bare match like `["oak_log"]` includes all axes. A state like `["oak_log[axis=x]"]` matches the full property set. The default namespace is `minecraft`. Paint operations accept a per-block `probability` between 0 and 1. Batch `seed` defaults to 0 for reproducibility.

## Limits

- Edits retain the input format, dimensions, raw offset, metadata, biomes and entities. Changing the type beneath a block entity fails unless `remove_block_entities` explicitly permits discarding that block entity. Newly placed containers have no inventory data. Changes do not move existing mobs.
- The editor checks block state syntax. It has no game registry, version conversion, support checks, neighbor updates or physics simulation. Check questionable palettes and placements in-game. Previews approximate colors and display blocks as opaque cubes.
- Only paletted Sponge v2/v3 files are supported. Legacy MCEdit, Litematica, Bedrock and Blockbench models require separate conversion. Limits include 83,886,080 cells, 65,536 palette indices, 128 MiB uncompressed NBT and a bounded isometric projection. Crop a preview if necessary.
- Use a dedicated local directory with trusted builds. The server edits files only. It does not connect to a running world or push files to your Minecraft server.

## Development

```sh
uv sync --locked
.venv/bin/ruff check src tests
.venv/bin/ruff format --check src tests
.venv/bin/pytest -q
```

The tests exercise both transports, restarting between calls, the sample recipes, independent NBT decoding, multibyte palette IDs, metadata preservation, editing, rendering and failure behavior. See the [Sponge v2](https://github.com/SpongePowered/Schematic-Specification/blob/master/versions/schematic-2.md) and [v3](https://github.com/SpongePowered/Schematic-Specification/blob/master/versions/schematic-3.md) specifications.

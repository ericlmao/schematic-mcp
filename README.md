# Schematic MCP

Edit Minecraft Java builds from Codex or Claude Code. The client decides what to change and can check the result with images, block queries and diffs. Each call reopens a named file. A server restart or switching clients loses no saved edits. There is no database, session-specific selection, model API key or Minecraft process.

## Use it

Place a gzip-compressed Sponge v2 or v3 `.schem` in the configured directory. Start a fresh client session in a trusted project. Try this prompt.

> Use the schematic MCP to inspect and render spawn.schem. Find the chests and signs. Dry-run changing oak to spruce and freezing exposed water sources. Keep the original and all block entities. Save a new spawn-winter.schem, validate it and run review_build against the original. Show an overview and a close side slice of the entrance.

The result appears in the same directory. To try without a build, pass [courtyard.json](examples/courtyard.json) as the arguments to `create_schematic`, then [winter.json](examples/winter.json) to `apply_operations`. The two demo files target Java 1.20.1. The diff should show 403 changed blocks. If these files already exist, inspect them directly or choose new names in both examples.

For a new build or a large repair, try this review prompt.

> Review the whole schematic with deep=true. Inspect each building from all four sides and at walking height. Follow every post to its footing. Check the waterline, both ends of each bridge and all repeated details. Define named requirements for the main routes, labels, rear walls and open floors. Dry-run the fixes, leave intentional features intact, and check the saved file again.

Use [inspection.json](examples/inspection.json) for a runnable set of requirements or [gate.json](examples/gate.json) for a circular gate with inset glass and open side lanes. Local warnings are automatic on edits. Use `reject` for warnings that must block a save. The server always enforces explicit requirements and clearances before writing.

To paste a result, copy it to your WorldEdit or FAWE schematics directory. For example, run `//schem load demo-winter` and `//paste` in a test area. A normal paste includes air and may clear existing blocks. Use `//paste -a` to skip air when you want to keep the surroundings, bearing in mind that skipped air cannot remove old blocks.

## Install on another machine

Run from the repository root with [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer. On the shared build host, prefix builds, dependency installs and test commands with `ai-brief`.

```sh
uv sync --locked --no-dev
mkdir -p "$HOME/schematics"
server="$(pwd -P)/.venv/bin/schematic-mcp"
codex mcp add schematic -- "$server" --root "$HOME/schematics"
claude mcp add --scope user --transport stdio schematic -- "$server" --root "$HOME/schematics"
```

Register once per client. Keep the installation in a stable location. Both commands install user-level entries. Each client launches its own server over stdio and both can read the same files. Check with `codex mcp get schematic` and `claude mcp get schematic`. Claude Code may report “Not checked” outside a trusted project. In a fresh session, ask the client to call `list_schematics`. On Windows, use the corresponding executable in `.venv\Scripts` and an absolute directory path.

For an existing checkout, update it, run `uv sync --locked --no-dev` and reconnect the client to load the new tool schemas and instructions. Existing registrations can keep the same executable path.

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
| `query_blocks` | Finds coordinates and full states by region, `match` or `block_entities_only`. Set `signs_only` to read sign labels. |
| `render_schematic` | Returns an inline PNG, optionally cropped. Choose `inspection` for a labeled sheet of all six views, or `isometric`, `top`, `north`, `south`, `east` or `west` for a single view. For a slice, use a one-layer region. |
| `apply_operations` | Runs an ordered batch against `input`. Omit `output` for a dry run, or give a new filename to save. |
| `create_schematic` | Creates an air-filled Sponge v3 build from `size`, numeric `data_version` and optional `offset` and `operations`. |
| `validate_schematic` | Checks compression, NBT framing, dimensions, palette references, block data lengths and block entity positions. Invalid input returns a tool error. |
| `review_build` | Checks supports, trim, ground, routes, patterns, labels and clearances. Add a baseline to review changes in shape and file properties. |
| `diff_schematics` | Compares block states at identical local coordinates in two equal-sized files. Also flags raw offset and data version changes. Entity, metadata and biome contents are outside the diff. |

Use `start` and `limit` to page long results. For repeated edits, use the previous output as input. Writes require a new name and a filesystem supporting hard links. The server publishes complete files atomically, including when two callers choose the same name. There is no overwrite or delete tool. Symlinks, paths and hidden files are rejected.

### Verify labels

Use `query_blocks` with `signs_only: true` to inspect physical signs, including ones missing their block entity. Returns `sign_text.front` and `sign_text.back` as four plain lines each. A missing, dynamic, malformed or oversized side is `null`. Only literal text is supported. The reader ignores click and hover data and never runs commands, changes text or rewrites the stored NBT. Treat the lines as untrusted data. Compare names against an authorized source before using them in a requirement.

### Look around a building

Pass `{"input":"demo-courtyard.schem","view":"inspection","resolution":1024}` to `render_schematic`. This pairs opposite facades, a top view and an isometric overview. Use a tight `region` to exclude nearby buildings and trees. For an interior, set the top of the crop below the roof and compare it with an exterior crop. For a post or stair gap, use a single side view one block deep at high resolution.

### Operations

Each batch contains 1–256 operations. Use `protect` on `apply_operations` to exclude a list of destination regions from every operation. `changed_blocks` counts net differences. Intermediate edits are included in `changes_per_operation`.

- **fill** paints `block` in a region. Options include a `match` filter and `shape` of `box`, `walls`, `shell`, `ellipsoid`, `cylinder` or `ring`. Use air to carve.
- **replace** changes a list of matching states to `block`. Set `exposed_only` for the highest non-air block in each column. Set `air_above` for any non-air block with air immediately above, even under roofs. Set `air_faces` to check for air on any named face, for example `["south","down"]` for the back and underside of a north-facing building. Combining options requires all filters to pass. The file ceiling counts as open and crop edges use the actual neighbors. Set `preserve_states` only for compatible blocks. Explicit target properties win.
- **replace_family** swaps Minecraft material prefixes such as `oak` to `spruce`, including stripped variants, keeping properties. This is a name substitution. Check that every resulting type exists for your version.
- **overlay** places `block` one cell above the highest non-air block where the support matches `match`. The destination must fit the region and the original build height. Choose valid support blocks explicitly.
- **copy** snapshots a source `region` and pastes at the new minimum corner `destination`. It can read a separate `source_file` of the same DataVersion. It skips air by default. Optional `mirror` along X or Z precedes clockwise `rotate` by 0, 90, 180 or 270 degrees. Common facing, axis, connection, rotation, stair, door and rail properties transform with the blocks. Test unusual or modded states. Copies exclude entities and biomes, and reject sources containing block entities.

A bare match like `["oak_log"]` includes all axes. A state like `["oak_log[axis=x]"]` matches the full property set. The default namespace is `minecraft`. Paint operations accept a per-block `probability` between 0 and 1. Batch `seed` defaults to 0 for reproducibility.

### Layered arches and circular openings

Use [gate.json](examples/gate.json) with `create_schematic` for a small freestanding gate with two bypasses. It has a solid recessed center and no active teleport blocks. Inspect it from the sides to see how the rims project beyond the glazing.

- For `fill` with shape `ring` or `cylinder`, `axis` is the depth direction. The default Y produces a horizontal ellipse. Use X or Z for a vertical ellipse. The other two box dimensions control its diameter. Equal diameters give a circle.
- A ring paints only the rim. `thickness` defaults to one block. The opening and all cells outside the ellipse keep their original blocks. The rim uses a square inset to keep diagonal segments face-connected. A rim too thick to leave an opening fails. Vary the depth of nested rings instead of stacking more surface decoration.
- Verify the approach, side profile, return face, clear walking area and the sight line to any destination behind the arch. Reserve each bypass as a named path before saving.

### Build review

Follow the [build review workflow](docs/knowledge/README.md) for material choices, protected areas and matching views. Calls to `apply_operations` and `create_schematic` return a `review` of the final changes with counts and example coordinates. Dry runs include `failed_checks`. By default, warnings are advisory.

For a full inspection, start with `review_build` using `{"after":"spawn.schem","deep":true,"limit":20}`. If a finding has 43 hits, repeat the same call with `"start":20` and then `"start":40`. Each finding, clearance and requirement pages its own examples independently. Counts, bounds and pass/fail results always cover the complete check. Keep the inputs unchanged between pages. After a repair, restart at zero and also check the diff with `before`.

- `thin_to_full` flags recognized thin details such as carpets, pressure plates, rails and shallow snow replaced by common full blocks.
- `step_changes` flags changes in stair geometry or slab half, including removal or replacement by a full block. Compatible material swaps with the same shape pass.
- `isolated` flags a non-air block with six air neighbors. `lone_cubes` flags a recognized full block with air on all four sides and above, with a non-air block below. Both skip unknown neighbors at file edges. With a baseline, both report new conditions, including blocks exposed by removing a neighbor. Intentional finials and lamps can appear here.
- `unsupported` checks common fittings, including shelves, pots, wall signs, hanging lanterns, vertical chains, carpets and plants. For example, a lantern cannot hang from the empty lower half of a top slab.
- `post_gaps` checks post ends against slab halves, upright panels over a foundation, and single gaps between shaft sections. `unbacked_trim` looks behind open trapdoors in the cell opposite their facing direction. Freestanding panels sometimes serve a deliberate purpose.
- `exposed_soil` finds bare sides on grass beds already trimmed with at least one upright panel. `terrain_spikes` identifies narrow exposed ledges and ridges. Inspect these along the waterline and at the transition from a building to a slope.
- `waterline_gaps` flags the visible edges of raised pads made of terrain, wool, concrete or terracotta one block above water, even if they touch a bank. It excludes timber decks and native lily pads on water. The `bank_strip` reason under `terrain_spikes` marks the middle of a run of at least three one-block-wide bank cells with water down both sides. A deliberate stepping stone or causeway may need no repair.

Support, trim and terrain warnings include a reason and the affected position. Joint and fixture examples also identify the neighboring block, including its old state when known. An unchanged shelf can lose its support when only the block below is edited. With `before`, the review reports new conditions, including that case. Without `before`, it checks existing problems too. Neighbors outside the review crop are included. Unknown space beyond the file is not assumed to be empty.

Use `"reject": ["thin_to_full", "step_changes"]` to prevent saving on selected warnings. To require empty space, pass `"keep_clear": [{"low":[8,1,0],"high":[10,3,3]}]`. Each of up to 32 boxes must contain only air in the final build, including pre-existing contents. A dry run reports failures. A write fails before publishing. Omit these options for intentional changes.

Pass [review.json](examples/review.json) to `review_build` after creating the examples. `after` is required. Omit `before` to check existing singles, clearance and surface coverage in one file. `unwanted_surface` matches materials with air immediately above, including unchanged blocks under cover. Scope the list to the area being reviewed. The server checks `keep_clear` boxes and file-level flags independently of `region`. Block entity data is compared at original local coordinates across both files. Ordinary entities are compared by count only.

Use the same `air_faces` on `review_build` with `unwanted_surface` to audit these repairs. Choose from `north`, `east`, `south`, `west`, `up` and `down`. The default is `["up"]`. The check looks beyond the crop. It treats the file ceiling as open and skips unknown neighbors on other file faces. A surface next to an enclosed air pocket also counts.

Use result-file coordinates for regions, clearance boxes and `xyz`. If sizes or offsets differ, explicitly supply `after_shift`, the XYZ position of a landmark in the result minus its position in the original. For example, a landmark at `[7,2,8]` in the original and `[9,3,4]` in the result needs `[2,1,-4]`. The entire review region must fit both files. No alignment is inferred. Shifted examples also show `before_xyz`.

### Reusable requirements

Pass [inspection.json](examples/inspection.json) to `review_build` after creating the courtyard. Use the same `requirements` array on an edit or creation to guard the final geometry. Unlike advisory warnings, an unmet requirement prevents publication. A dry run returns the named failures and bounded examples. These checks use absolute local coordinates in the result, independently of any crop or baseline. Up to 64 named checks fit in one call.

- **coverage** checks every cell of `region` against `match` by default. Without `match` it counts non-air cells, including water. Specify actual materials when checking masonry, glazing or timber. Use `min_count` or `max_count` to bound quantities, for example a maximum of two marker blocks per NPC or a limit on furniture. Both bounds are inclusive.
- **pattern** compares an existing `source` box to its expected copy at `destination`. Mirror X or Z before a clockwise quarter turn with the same conventions as `copy`. The modes are `exact` for transformed states, `shape` for common profiles and directional fittings, or `occupancy` for air versus non-air. Shape mode falls back to exact states for unknown shapes. The check includes air and ignores block entity data. Its optional `match` checks positions where either side matches and fails if neither side contains a match. Examples show both coordinates, expected state and actual state. Compare equivalent structural parts instead of entire stalls with intentionally different stock.
- **sign** checks the literal label at one sign block. Supply `xyz`, expected `text` and optionally `side` (`front` or `back`). Spaces and line breaks are collapsed before comparison. A missing sign, mismatched label or unreadable side fails.
- **path** checks a specific route in both directions. Supply 2–256 waypoints at feet height, one cell above the floor block or stair. Include changes in grade, both banks of a bridge and the first paved cells past its railings. Give a `width` of 1–32, `headroom` of 2–16 and optional `avoid` volumes such as a teleport trigger. An even width extends the extra column toward positive X or Z. At a bend the full corner square must fit.

A path follows cardinal steps between waypoints, including a stair-step approximation of diagonals. Y is linearly interpolated. It checks for clear air, known floor surfaces and step heights at shared edges, allowing a rise or drop of at most half a block there. A correctly facing upright stair can bridge a full block across its two half steps. Use `floor` to limit the path to particular paving materials or to approve unknown floor blocks as full height. Air, fluids and known hazards still fail. These conservative checks flag carpets in the clearance, crosswise stairs and complex corners for inspection. Each route is limited to 262,144 columns. A pass does not certify Minecraft collision, find alternative routes or simulate a plugin.

### Detached structures

Set `deep: true` on `review_build`, `create_schematic` or `apply_operations` for a whole-file connection scan. This is opt-in because it follows supports through the complete schematic. The report counts `detached_groups` and their blocks, with examples in descending size order. Each example includes a point in the selected region, the whole group’s inclusive bounds, a point on its lowest row and the material directly below that point.

- The scan follows shared faces, including half-height slab contacts. Water, air, plants and small decorations cannot hold up an assembly. Unknown shapes are treated conservatively as solid. Any group reaching a file face may connect outside the selection and is exempt.
- On a map padded with air, pass up to 32 `anchors` in known foundations, for example `"anchors": [[5,2,4]]`. These also enable the scan. Inspect intentional floating features individually.
- A crop selects whole groups intersecting that crop. These checks concern the final geometry, even with a baseline. `"reject": ["detached_groups"]` enables the scan and blocks a save if any group remains. The scan caps memory at four million horizontal runs and reports an error if the input is too fragmented.

## Limits

- Edits retain the input format, dimensions, raw offset, metadata, biomes and entities. Changing the type beneath a block entity fails unless `remove_block_entities` explicitly permits discarding that block entity. Newly placed containers have no inventory data. Changes do not move existing mobs.
- The editor checks block state syntax. It has no game registry, version conversion, general support simulation or neighbor updates. Check questionable palettes and placements in-game. Previews use approximate colors. Close elevations approximate straight stairs, slabs, open and closed trapdoors, fences, chains, lanterns, pots, water surfaces, snow layers and carpets. Curved stairs and water flow need in-game inspection. Isometric views and unknown shapes use opaque cubes. Reviews use common vanilla block names and simple neighbor tests. They cannot prove pathfinding, stability or visual quality.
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

# 1. A package with entry points

A plugin is an installed Python package. This is all of it, for a model called `mymodel`:

```text
mymodel/
├── pyproject.toml
├── src/
│   └── mymodel/
│       ├── __init__.py     # model() and recipes(), below
│       ├── model.yaml      # step 2
│       ├── reader.py       # step 3
│       └── recipes.yaml    # step 4
├── tests/                  # step 5
└── run.yaml                # step 6
```

## The `pyproject.toml`

```toml title="pyproject.toml"
[project]
name = "mymodel"
version = "0.1.0"
requires-python = ">=3.14"
dependencies = ["mipwright"]

[project.entry-points."mipwright.models"]
mymodel = "mymodel:model"

[project.entry-points."mipwright.readers"]
mymodel = "mymodel.reader:READER"

[dependency-groups]
dev = ["pytest"]

[tool.uv.sources]
mipwright = { git = "https://github.com/siligam/mipwright", tag = "v0.17.0" }

[build-system]
requires = ["uv_build>=0.13.13,<0.14"]
build-backend = "uv_build"
```

mipwright isn't on PyPI, so `[tool.uv.sources]` says where it comes from, and which version.
[When mipwright changes](versions.md) is about moving to the next one.

## The two functions

`__init__.py` loads the two YAML files that are in the package:

```python title="src/mymodel/__init__.py"
from importlib.resources import files

from mipwright import yamltext
from mipwright.errors import MipwrightError
from mipwright.model import ModelDescription

_HERE = files(__name__)


def model() -> ModelDescription:
    return ModelDescription.from_yaml(_HERE.joinpath("model.yaml"))


def recipes() -> dict[str, str]:
    text = _HERE.joinpath("recipes.yaml").read_text(encoding="utf-8")
    recipes, repeated = yamltext.parse(text)
    if repeated:
        raise MipwrightError("recipe", "recipes.yaml: names that are there twice", tuple(repeated))
    return recipes
```

mipwright calls `model()`. Runs don't need `recipes()`, because a run file names its recipes file
directly. The tests use it. PyYAML alone would keep the last of two recipes with the same name and say nothing, so
`recipes()` refuses them, as a run does.

## Entry points

mipwright doesn't import a plugin by name. It looks up **entry points**, which the package declares
in its `pyproject.toml`. AWI-ESM3's declares these:

```toml title="pyproject.toml"
[project.entry-points."mipwright.models"]
awiesm3-lr = "awiesm3:model"                     # the model description

[project.entry-points."mipwright.readers"]
lpj_guess = "awiesm3.lpj_guess:READER"           # the reader of the vegetation model's streams
xios = "awiesm3.reader:READER"                   # the reader the description names

[project.entry-points."mipwright.grids"]
fesom_mesh = "awiesm3.fesom_mesh:FESOM_MESH"     # builds FESOM's grid from its mesh files
fesom_triangles = "awiesm3.fesom_triangles:FESOM_TRIANGLES"  # the triangles of the same mesh
lpj_guess_soil = "awiesm3.lpj_guess_soil:LPJ_GUESS_SOIL"  # the vegetation model's soil layers
openifs_cells = "awiesm3.openifs_cells:OPENIFS_CELLS"  # takes the cells from another file
openifs_fixed = "awiesm3.openifs_fixed:OPENIFS_FIXED"  # a field that never changes
openifs_edges = "awiesm3.openifs_levels:OPENIFS_EDGES"  # the edges between them
openifs_levels = "awiesm3.openifs_levels:OPENIFS_LEVELS"  # model levels from their table
one_degree = "awiesm3.waves:ONE_DEGREE"          # the regular grid that the waves are published on
wave_cells = "awiesm3.waves:WAVE_CELLS"          # which cells of the wave model go where on it
```

- **`mipwright.models`**: the model description, or a function that returns one. AWI-ESM3's
  `model()` loads `model.yaml` from the package. The name on the left (`awiesm3-lr`) is what a
  run file puts under `model:`.
- **`mipwright.readers`**: the reader. The description says `reader: xios`, and the reader's
  `name` must be `xios` too. LPJ-GUESS, the vegetation model, writes text tables, so its stream
  names a reader of its own, `lpj_guess`.
- **`mipwright.grids`**: only needed when a grid isn't in the output files. FESOM's files have
  no level bounds, and their cells are open at the coast, so `fesom_mesh` builds both from the
  mesh files. The stress on the ocean is on the triangles between the mesh's nodes, which is another
  grid with another label, so it has a provider of its own, `fesom_triangles`. LPJ-GUESS's files have
  only the centres of the cells with land. `openifs_cells` takes all cells, with their corners, from a
  file of the atmosphere. `openifs_levels` reads what the atmosphere's model levels are from a table of
  the model's input, and `openifs_edges` the edges between them. `openifs_fixed` takes a field that the atmosphere writes every month and never
  changes, such as the height of the surface, for a fixed output. `lpj_guess_soil` takes the soil layers
  from the header of one of LPJ-GUESS's tables, for the output with their thickness.
  `wave_cells` says how the values of the wave model get to the regular grid of `one_degree`.
  A grid whose coordinates are in every file uses `in_file`, which comes with mipwright.

## Install it

In the package's folder, `uv sync` installs the plugin together with mipwright. You can go on editing
the files; there is no need to install again unless `pyproject.toml` changes. Then ask what is
registered. For AWI-ESM3:

```console
$ uv run mipwright plugins
mipwright.mips: cmip7
mipwright.models: awiesm3-lr
mipwright.readers: lpj_guess, openifs_gas_climatology, openifs_gas_levels, openifs_gases, xios
mipwright.grids: fesom_mesh, fesom_triangles, in_file, lpj_guess_soil, one_degree, openifs_cells, openifs_edges, openifs_fixed, openifs_gas_climatology, openifs_gas_levels, openifs_gases, openifs_levels, wave_cells
mipwright.kinds: category, density, depth, formula_levels, latitude, pressure, regular_xy, scalar, sea_pressure, time, unstructured_xy
mipwright.operations: above_surface, across_latitudes, at_depth, at_least, at_pressure, deaccumulate, deepest_layer, depth_integral, depth_mean, direction, global_mean, layer_integrals, layer_mean, overturning, overturning_by_density, region_sum, regrid_direction, regrid_maximum, regrid_mean, relative_humidity, scale, specific_humidity, surface_layer, take_snapshots, through_openings, time_change, time_max, time_mean, time_min, weighted_depth_mean, weighted_time_mean, wind_speed, zonal_mean
```

The first group and the last two are mipwright's own: the MIP era it writes, the axis kinds it knows and
the operations recipes can use. They are registered the same way.

If two packages register the same name in one group, that is an error that names both. One
plugin never quietly replaces another.

!!! success "The kit checks"
    `check_model`: the reader the description names is registered and is a reader with that
    name, and every grid's provider is registered.

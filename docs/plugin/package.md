# 1. A package with entry points

A plugin is an installed Python package. mipwright doesn't import it by name. It looks up
**entry points**, which the package declares in its `pyproject.toml`. AWI-ESM3's declares three:

```toml title="pyproject.toml"
[project.entry-points."mipwright.models"]
awiesm3-lr = "awiesm3:model"                     # the model description

[project.entry-points."mipwright.readers"]
xios = "awiesm3.reader:READER"                   # the reader the description names

[project.entry-points."mipwright.grids"]
fesom_mesh = "awiesm3.fesom_mesh:FESOM_MESH"     # builds FESOM's grid from its mesh files
```

- **`mipwright.models`**: the model description, or a function that returns one. AWI-ESM3's
  `model()` loads `model.yaml` from the package. The name on the left (`awiesm3-lr`) is what a
  run file puts under `model:`.
- **`mipwright.readers`**: the reader. The description says `reader: xios`, and the reader's
  `name` must be `xios` too.
- **`mipwright.grids`**: only needed when a grid isn't in the output files. FESOM's files have
  no level bounds, and their cells are open at the coast, so `fesom_mesh` builds both from the
  mesh files.
  A grid whose coordinates are in every file uses `in_file`, which comes with mipwright.

The package also has a `recipes()` function that loads its `recipes.yaml`. Runs don't need it,
because a run file names its recipes file directly. The tests use it.

Install the package next to mipwright and ask what is registered:

```console
$ mipwright plugins
mipwright.models: awiesm3-lr
mipwright.readers: xios
mipwright.grids: fesom_mesh, in_file
mipwright.kinds: depth, pressure, regular_xy, scalar, time, unstructured_xy
mipwright.operations: above_surface, deaccumulate, global_mean, relative_humidity, scale, specific_humidity, surface_layer, time_max, time_mean, time_min, wind_speed
```

The last two groups are mipwright's own: the axis kinds it knows and the operations recipes can
use. They are registered the same way.

If two packages register the same name in one group, that is an error that names both. One
plugin never quietly replaces another.

!!! success "The kit checks"
    `check_model`: the reader the description names is registered and is a reader with that
    name, and every grid's provider is registered.

# mipwright

CMORization where a model plugs in as data and every output is checked against what CMIP asks for.

Status: an early version. Names and file formats can still change, and the [changelog](CHANGELOG.md)
says when they do. The example model is AWI-ESM3 (OpenIFS and its wave model through XIOS, FESOM2/REcoM, LPJ-GUESS). In the CMIP7 files
mipwright has written from its real output, the official CMIP7 checker finds nothing, except two known
findings on outputs for a latitude band. The [status page] says what works and what is missing.

**[Read the documentation](https://siligam.github.io/mipwright/)** on its own site. The pages in
`docs/` are its source, and GitHub doesn't show their diagrams. The [design] says how mipwright
fits together, and the [decisions] say why.

## The idea

Four things are kept apart, each owned by someone different:

- **What the model writes** (model plugin, mostly YAML): its grids, the streams of files it
  writes, its variables with their units and masks. A reader brings its files to one canonical form.
- **The science** (recipe): one expression per output, over the model's variables,
  e.g. `phyn + phyd + phyc_cocco`. A direct variable is just its name.
- **What CMIP asks for** (spec): compiled from the data request, the CMOR tables and the grid.
- **How each kind of axis is finished and checked** (axis kinds): time, a regular lat/lon plane,
  a cell index with vertices, a latitude alone, pressure levels, model levels with their formula, depth in
  the ocean and the soil, classes of density, layers between two pressures of the sea water.

Renaming, bounds, attributes and encodings follow from the spec, so nobody writes them by hand.

## Using it

To use it for a model run, [install] it with uv. It needs Python 3.14 or newer, which uv installs too.
To try it without a model, follow the [quick start]: it makes up a year of model output and turns it
into two CMIP7 files.

A run file (YAML) says what changes with every run: the model, the recipes, who made the data,
where the files are and where the output goes. The example has one:
[examples/awiesm3/run.yaml](examples/awiesm3/run.yaml).

```sh
mipwright versions install           # once: vocabulary and descriptions, needs network
mipwright explain ocean.zos.tavg-u-hxy-sea.mon.glb run.yaml   # what CMIP asks for, next to what the model has
mipwright diagnose run.yaml          # every stage of every output against the input; writes nothing
mipwright diagnose run.yaml --json   # the same report as data
mipwright diagnose run.yaml --jobs auto   # the same report, several outputs at a time
mipwright run run.yaml               # write the outputs and a run record for each
mipwright run run.yaml --jobs auto   # the same, as many files at a time as there are cores and memory for
mipwright run run.yaml --missing     # after a failure, or with more years: write only what isn't there yet
mipwright run run.yaml --only atmos.tas.tavg-h2m-hxy-u.mon.glb   # only this output
mipwright status run.yaml            # which outputs are done, running, out of date, failed or missing
mipwright watch run.yaml             # the same on a full screen, kept up to date while a run goes on
mipwright compare OLD NEW            # what differs between two versions, given by their records folders
mipwright crosscheck FOLDER          # whether related outputs fit together, such as a monthly mean and its days
mipwright record FILE --records cmorized/records   # how a file was made, even if it was renamed
```

`diagnose` runs the stages `run` runs (recipe, spec, identity, files, read, years, time,
units, finish), goes on past a failing stage wherever it can, and reports every problem in one pass.
Start a new model or recipe with it. The run file's `input.years` must be covered by the data
from start to end; `input.months: [first, last]` narrows that for a short test run. Data beyond
that span (a file holding several years) is cut: only the run's time steps are written.

A model is a Python package that registers a model description (YAML), a reader and, if needed,
a grid provider through entry points; the example shows how, and
[Adding your model] walks through writing one. The conformance
kit (`mipwright.conformance`) checks a plugin on its own files. `mipwright plugins` lists what is
installed, and `mipwright grids` finds the CMIP7 label of a grid.

## Development

```sh
uv sync
uv run mipwright versions install  # once: the CMIP7 vocabulary and descriptions
uv run pytest -n 8 --dist loadfile
uv run pre-commit install    # once per clone: ruff and ty before every commit
uv run mipwright plugins
```

Changes to `main` go through a pull request, and its checks have to pass. [Working on mipwright] has the
rules, and says where a change goes.

## License

[MIT](LICENSE). The CMOR tables in `src/mipwright/mips/cmip7/data/` have [their own](src/mipwright/mips/cmip7/data/LICENSE)
(BSD 3-Clause).

[design]: https://siligam.github.io/mipwright/design/
[decisions]: https://siligam.github.io/mipwright/development/decisions/
[install]: https://siligam.github.io/mipwright/using/#install-it
[quick start]: https://siligam.github.io/mipwright/quickstart/
[Adding your model]: https://siligam.github.io/mipwright/plugin/
[status page]: https://siligam.github.io/mipwright/status/
[Working on mipwright]: https://siligam.github.io/mipwright/development/

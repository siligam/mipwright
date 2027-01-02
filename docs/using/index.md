# Using mipwright

These pages are for the person who turns a model run into CMIP7 files. If you haven't seen
mipwright work yet, the [quick start](../quickstart.md) takes a few commands. The model is already
known to mipwright: someone wrote its plugin ([Adding your model](../plugin/index.md)), and
`mipwright plugins` lists it:

```console
$ mipwright plugins
mipwright.models: awiesm3-lr
mipwright.readers: lpj_guess, openifs_gas_climatology, openifs_gas_levels, openifs_gases, xios
mipwright.grids: fesom_mesh, fesom_triangles, in_file, lpj_guess_soil, one_degree, openifs_cells, openifs_edges, openifs_fixed, openifs_gas_climatology, openifs_gas_levels, openifs_gases, openifs_levels, wave_cells
...
```

## Install it

mipwright needs Python 3.14 or newer. [uv](https://docs.astral.sh/uv/) installs that too. In a folder of
your own, install mipwright and the plugin of your model. For AWI-ESM3, whose plugin is in mipwright's
repository:

```sh
uv venv --python 3.14
uv pip install "mipwright @ git+https://github.com/siligam/mipwright@v0.17.0" \
  "awiesm3 @ git+https://github.com/siligam/mipwright@v0.17.0#subdirectory=examples/awiesm3"
source .venv/bin/activate
mipwright --version
```

`v0.17.0` is the version. Keep to one version for a set of outputs: files made by another one count as
[out of date](running.md#after-a-failure).

These pages can be a little ahead of that version. What isn't released yet is in the
[changelog](https://github.com/siligam/mipwright/blob/main/CHANGELOG.md) under "Unreleased".

The CMOR tables mipwright is tested with are part of the package. Two things are not: the CMIP7
vocabulary, and the data request's descriptions, which become each file's `comment`. Install them
once. This needs network:

```console
$ mipwright versions install
... downloading data request v1.2.2.6 (about 30 MB), for the descriptions
... downloading cmip7 2.5.13
... downloading universe 3.4.16
tables DR-1.2.2.6-v1.0.1 are in the package, their descriptions are installed
vocabulary 2.5.13 (universe 3.4.16) is installed
```

A run that needs another version of the tables or the vocabulary names it in its run file
([Tables and vocabulary versions](run-file.md#tables-and-vocabulary-versions)).

### To change AWI-ESM3's plugin

What you installed this way is a copy, not meant for editing. That is enough for recipes, because the run file can name a
recipes file of your own. To add a variable to the model description, or to change the reader, work in a clone, as
in the [quick start](../quickstart.md):

```sh
git clone https://github.com/siligam/mipwright.git
cd mipwright
uv sync
```

The plugin is in `examples/awiesm3`, and what you change there counts at once. The clone is the newest state, and so is
this website. For the state of a release, run `git checkout v0.17.0` before `uv sync`.

## The two files

What is left is two files and a few commands. A round goes like this:

1. **[The run file](run-file.md)** says whose run it is, where its files are, which years to
   write and where the outputs go. One per run.
2. **[Recipes](recipes.md)** say how each CMIP7 output is made from the model's variables. The
   plugin brings a set of them. You add or change recipes when you want other outputs:
   [From an output to its recipe](new-recipe.md) shows how to find one.
3. **`mipwright diagnose`** runs every stage on the real files and writes nothing. It reports
   every problem of every output in one pass. [Reading the report](diagnose.md) explains what
   it says and which file to change for each problem.
4. **`mipwright run`** writes the files. Each one gets a run record that says how it was made,
   including anything mipwright had to assume. [Running](running.md) shows what to look at when
   it is done, and what to do after a failure. [The run record](records.md) explains every entry.

These help on the way:

| Command | When you want to |
|---|---|
| [`mipwright explain`](new-recipe.md#1-read-what-cmip-asks-for) | read what CMIP asks for in one output, next to what the model has |
| [`mipwright status`](following.md#how-far-is-it) | see which outputs are done, running, out of date, failed or missing |
| [`mipwright watch`](following.md#watch-a-run) | follow a run on a full screen (needs `mipwright[tui]`) |
| [`mipwright run --missing`](running.md#after-a-failure) | write the rest after a failure, or the new years when the model has run on |
| [`mipwright compare`](comparing.md#what-changed-between-two-versions) | see what changed between two versions of the outputs |
| [`mipwright crosscheck`](comparing.md#do-the-outputs-fit-together) | check related outputs against each other, such as a monthly mean and its daily values |
| [`mipwright record`](records.md#the-record-of-a-file) | see how a file was made, even if it was copied or renamed |
| [`mipwright versions`](run-file.md#tables-and-vocabulary-versions) | use other CMIP7 tables or another vocabulary |
| [`mipwright grids`](../plugin/model.md) | find the CMIP7 label of a grid, for a model description |

[Command line](../reference/cli.md) lists every command and option. To look at the values on the way, or to try
a recipe in a notebook, take the same steps [in Python](python.md).

When mipwright refuses something, it says why and names the part at fault.
[When mipwright says no](refusals.md) collects the refusals you are most likely to meet, by
stage, with what to do about each one.

!!! tip "Start small"
    `--only <branded name>` (repeatable) works on one output at a time, and `input.months` in
    the run file narrows a test to a few months. `diagnose`, `run`, `status`, `watch` and
    `compare` all take `--only`.

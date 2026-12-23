# Using mipwright

These pages are for the person who turns a model run into CMIP7 files. If you haven't seen
mipwright work yet, the [quick start](../quickstart.md) takes a few commands. The model is already
known to mipwright: someone wrote its plugin ([Adding your model](../plugin/index.md)), and
`mipwright plugins` lists it:

```console
$ mipwright plugins
mipwright.models: awiesm3-lr
mipwright.readers: xios
mipwright.grids: fesom_mesh, in_file
...
```

## Install it

mipwright needs Python 3.14 or newer. [uv](https://docs.astral.sh/uv/) installs that too. In a folder of
your own, install mipwright and the plugin of your model. For AWI-ESM3, whose plugin is in mipwright's
repository:

```sh
uv venv --python 3.14
uv pip install "mipwright @ git+https://github.com/siligam/mipwright@v0.1.0" \
  "awiesm3 @ git+https://github.com/siligam/mipwright@v0.1.0#subdirectory=examples/awiesm3"
source .venv/bin/activate
mipwright --version
```

`v0.1.0` is the version. Keep to one version for a set of outputs: files made by another one count as
[out of date](records.md#after-a-failure).

The CMOR tables mipwright is tested with are part of the package. Two things are not: the CMIP7
vocabulary, and the data request's descriptions, which become each file's `comment`. Install them
once. This needs network:

```console
$ mipwright versions install
... downloading data request v1.2.2.6 (about 30 MB), for the descriptions
... downloading cmip7 2.5.11
... downloading universe 3.4.12
tables DR-1.2.2.6-v1.0.1 are in the package, their descriptions are installed
vocabulary 2.5.11 (universe 3.4.12) is installed
```

A run that needs another version of the tables or the vocabulary names it in its run file
([Tables and vocabulary versions](run-file.md#tables-and-vocabulary-versions)).

## The two files

What is left is two files and two commands. A round goes like this:

1. **[The run file](run-file.md)** says whose run it is, where its files are, which years to
   write and where the outputs go. One per run.
2. **[Recipes](recipes.md)** say how each CMIP7 output is made from the model's variables. The
   plugin brings a set of them. You add or change recipes when you want other outputs.
3. **`mipwright diagnose`** runs every stage on the real files and writes nothing. It reports
   every problem of every output in one pass. [Reading the report](diagnose.md) explains what
   it says and which file to change for each problem.
4. **`mipwright run`** writes the files. Each one gets a run record that says how it was made,
   including anything mipwright had to assume. [Files and records](records.md) shows what to
   look at before the files leave your hands. `mipwright status` says how far a run file is, and
   `mipwright compare` what changed between two versions.

When mipwright refuses something, it says why and names the part at fault.
[When mipwright says no](refusals.md) collects the refusals you are most likely to meet, by
stage, with what to do about each one.

!!! tip "Start small"
    `--only <branded name>` (repeatable) works on one output at a time, and `input.months` in
    the run file narrows a test to a few months. Both commands take `--only`.

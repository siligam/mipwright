# The run file

A run file holds what changes from one run to the next, and nothing about a single output. Here
is AWI-ESM3's example, `examples/awiesm3/run.yaml`, in full:

```yaml title="examples/awiesm3/run.yaml"
model: awiesm3-lr                 # (1)!
recipes: src/awiesm3/recipes.yaml # (2)!
identity:                         # (3)!
  activity_id: CMIP
  institution_id: AWI
  source_id: AWI-ESM3-5-2-cc-LR
  experiment_id: esm-hist
  variant_label: r1i1p1f1
  license_id: CC-BY-4.0
  parent:                         # (4)!
    variant_label: r1i1p1f1
    time_units: days since 1850-01-01
    branch_time_in_parent: 1826
    branch_time_in_child: 0
input:
  directory: outdata              # (5)!
  years: [1850, 1851]
  grids:
    core3: /path/to/fesom2/core3  # (6)!
output:
  root: cmorized                  # (7)!
```

1.  The model, by the name its plugin registers. `mipwright plugins` lists them.
2.  Branded name → recipe. A path relative to the run file.
3.  Checked against the CMIP7 vocabularies when the file is loaded.
4.  Only for an experiment that has a parent. The vocabulary names the parent experiment;
    you describe the branch.
5.  Relative to the run file. The model description's file patterns start here.
6.  Where the ocean mesh is on this machine. Only outputs on that grid need it.
7.  Relative to the run file. Outputs go below it, in the CMIP7 directory layout, and the run
    records in `records/<version>/`.

## The sections

**`model`** names a model description. Everything about the model (its grids, its streams of
files, its variables) comes from there, not from the run file.

**`recipes`** points at a YAML file that maps each output's branded name to its recipe. The
plugin's own file is a good start. Copy it next to your run file if you want to change it.

**`identity`** says who made the data. Every value is checked against the CMIP7 vocabularies:
`institution_id`, `source_id`, `experiment_id`, `activity_id` and
`license_id` must be registered there, and `variant_label` must look like `r1i1p1f1`. If the
experiment has a parent (`esm-hist` branches from `esm-piControl`), `parent` describes the
branch: the parent's variant label, its time units, and the branch times in parent and child.
`parent.source_id` defaults to your own. The parent's experiment and activity come from the
vocabulary, so you don't write them.

**`input`** says where the model's output is and which years to write. `directory` is the
run's output directory; the model description's file patterns are relative to it.
`years: [first, last]` is the span, both years included. `grids` is for a grid that is built from
files of its own, such as FESOM's mesh: it says where those files are on this machine, by the
grid's name in the model description. AWI-ESM3's `oifs_levels` is another one: its file is OpenIFS's table of
levels, `vtable_L91`. `oifs_edges`, the edges between the levels, takes the same one. Without it, outputs on such a grid
are refused.

**`output`** says where to write. `root` is the top directory. `version` is the version
directory of the CMIP7 layout (`v20261221`), and defaults to today's date.

**`select`** (optional) lists the outputs to write, by the names they have in the recipes file. Without it, every recipe in
the recipes file is selected. `--only` on the command line overrides it for one call.

**`cmip`** (optional) names the versions of the CMOR tables and of the CMIP7 vocabulary:

```yaml title="run.yaml"
cmip:
  tables: DR-1.2.2.5-v1.0.2
  vocabulary: 2.5.12
```

The tables say what each output must look like: its units, axes and attributes. The vocabulary
says which names are registered: models, grids, experiments.

You can name both, one or neither. For what you leave out, a run uses the version your mipwright
was tested with: tables `DR-1.2.2.6-v1.0.1`, which come with mipwright, and vocabulary 2.5.11. A
version you name is used exactly, and must be installed. `latest` is refused, because the same
run file would mean something else next month. Other versions than the tested ones are fine:
`diagnose` and `run` say so, and the run record marks it
([ADR 0024](../adr/0024-choosing-table-and-vocabulary-versions.md)).

## Tables and vocabulary versions

New vocabularies come out often, mostly to register models and grids. New tables follow the
data request. `mipwright versions` shows what you have:

```console
$ mipwright versions
tables      DR-1.2.2.5-v1.0.2
tables      DR-1.2.2.6-v1.0.1 (in the package), tested: the default
vocabulary  2.5.11 (universe 3.4.12), tested: the default
vocabulary  2.5.12 (universe 3.4.15)
```

`mipwright versions install` installs the tested vocabulary, and the data request's descriptions
for the tables in the package. With a version it installs that one: a number like `2.5.12` is a
vocabulary, and comes with the universe it was built with. A name like `DR-1.2.2.5-v1.0.2` is a release of the tables, and comes with the descriptions from
its data request, which become each file's `comment`:

```console
$ mipwright versions install DR-1.2.2.5-v1.0.2
... downloading tables DR-1.2.2.5-v1.0.2
... downloading data request v1.2.2.5 (about 30 MB), for the descriptions
tables DR-1.2.2.5-v1.0.2 are installed
```

To move a run to the newest of both, let mipwright write the versions into the run file. The
rest of the file, comments too, stays as it is:

```console
$ mipwright versions update run.yaml
tables DR-1.2.2.6-v1.0.1 are in the package, their descriptions are installed
vocabulary 2.5.12 (universe 3.4.15) is installed
.../run.yaml now names them (before: tables DR-1.2.2.5-v1.0.2, vocabulary 2.5.11)
```

Only `versions install` and `versions update` use the network. `run` and `diagnose` never
download, so on a cluster, install where there is network, before you submit the job. None of
these commands reads or changes the version that is active for your account in esgvoc.

## The span

The data must cover the run from its first day to its last. A file missing in the middle leaves
a gap the reader sees. A file missing at either end leaves no gap at all, just a shorter time
series, so the `years` stage checks the ends.

For a short test, `input.months: [first, last]` narrows the span: from month `first` of the
first year to month `last` of the last year. With `years: [1850, 1851]` and `months: [1, 9]`,
the run covers January 1850 to September 1851, and the output file is named `..._185001-185109.nc`.

A file holding more than the span is fine. `diagnose` says how much it cuts away:

```text
  years    ok
    note: cut to the run: 21 of 24 time steps, 1850-01-16 12:00:00 to 1851-09-16 00:00:00
```

Many experiments have a start and an end in the CMIP7 vocabulary. If your years go beyond them, the files are written
all the same, and `diagnose` and `run` say so:

```text
warning: input.years: [2015, 2024], but esm-hist goes from 1850 to 2021 in the vocabulary. That can be right, such as for a run that went on for longer; else look at the identity
```

If the run went on for longer, all is well, but think of it before you publish the files: the
[run record](records.md) has the warning too. If not, the identity may come from another run file, or these years belong
to a scenario such as `esm-scen7-m` ([ADR 0070](../adr/0070-unusual-but-right-gets-a-warning.md)).

## Mistakes in the run file

A run file is checked as a whole when it is loaded, and every problem is listed at once:

```console
$ mipwright diagnose bad.yaml
[edge] .../bad.yaml: problems in the run file
  - selct: unknown key (known: model, recipes, identity, input, output, select, cmip)
  - input.years: [1851, 1850], expected [first, last]
  - identity.parent: esm-hist has a parent (esm-piControl); describe the branch
```

A name the vocabularies don't know is caught the same way:

```text
  - identity.institution_id: 'AWl' is not a CMIP7 institution
```

`[edge]` means the problem is at the edge of mipwright: in the run file or on the command line.

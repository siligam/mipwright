# Run file

A YAML file, usually `run.yaml`. The smallest one that works:

```yaml title="run.yaml"
model: awiesm3-lr
recipes: recipes.yaml
identity:
  activity_id: CMIP
  institution_id: AWI
  source_id: AWI-ESM3-5-2-cc-LR
  experiment_id: amip
  variant_label: r1i1p1f1
  license_id: CC-BY-4.0
input:
  directory: outdata
  years: [1979, 1980]
output:
  root: cmorized
```

`recipes`, `input.directory` and `output.root` are relative to the run file, not to the folder
you are in. The file is checked as a whole when it is loaded, and every problem is listed.
A key that is there twice is a problem too.
Explained in [The run file](../using/run-file.md).

## Top level

| Key | Required | Value |
|---|---|---|
| `model` | yes | A model's registered name. `mipwright plugins` lists them. |
| `recipes` | yes | Path of the [recipes file](recipes.md). |
| `identity` | yes | Who made the data, and in which run: [below](#identity). |
| `input` | yes | What to read: [below](#input). |
| `output` | yes | Where to write: [below](#output). |
| `select` | no | A list of outputs, at least one, by their names in the recipes file. Default: every recipe in the recipes file. |
| `cmip` | no | Versions of the tables and the vocabulary: [below](#cmip). |

Any other key is an error, here and in every section.

## `identity`

Every value is checked against the CMIP7 vocabulary.

| Key | Required | Value |
|---|---|---|
| `activity_id` | yes | The experiment's activity. One that doesn't match the experiment is refused. |
| `institution_id` | yes | A registered institution. |
| `source_id` | yes | A registered model. |
| `experiment_id` | yes | A registered experiment. |
| `variant_label` | yes | `r<n>i<n>p<n>f<n>`, like `r1i1p1f1`. The `i` part may be a year and month with a letter, like `i196011a`. |
| `license_id` | yes | A registered licence, like `CC-BY-4.0`. |
| `parent` | if the experiment has one | The branch: [below](#identityparent). An error if the experiment has no parent. |

### `identity.parent`

The parent's experiment and activity come from the vocabulary.

| Key | Required | Value |
|---|---|---|
| `variant_label` | yes | The parent run's variant label. |
| `time_units` | yes | The parent's time units, in days, like `days since 1850-01-01`. |
| `branch_time_in_parent` | yes | A number, in those units. |
| `branch_time_in_child` | yes | A number. |
| `source_id` | no | The parent's model. Default: your own `source_id`. |

## `input`

| Key | Required | Value |
|---|---|---|
| `directory` | yes | The run's output directory. The model description's file patterns start here. |
| `years` | yes | `[first, last]`, both included. If the vocabulary has a start or an end for the experiment, the years can't go beyond it: 1850 to 2021 for `esm-hist`. |
| `months` | no | `[first, last]`, each 1 to 12: the run starts at month `first` of the first year and ends with month `last` of the last year. Default `[1, 12]`. |
| `grids` | if an output needs one | Grid names and where their files are, like `{core3: /path/to/mesh}`: for a grid built from files of its own. Relative to the run file. It comes before the grid's `path` in the model description. |

The data must cover this span, and what lies outside it is cut.

## `output`

| Key | Required | Value |
|---|---|---|
| `root` | yes | The top directory. Files go below it in the CMIP7 layout, run records in `records/<version>/`, and [what happened in each run](../using/records.md#what-happened-in-each-run) in `records/runs/`. |
| `version` | no | The version directory, like `v20261222`. Default: today's date (UTC). |

A file that exists is never overwritten, and none is written next to one with some of the same years.
A long run becomes [several files](../using/running.md#a-long-run-becomes-several-files).

## `cmip`

| Key | Required | Value |
|---|---|---|
| `era` | no | The MIP era. Default, and so far the only one: `cmip7`. |
| `tables` | no | A release of the CMOR tables. Default: `DR-1.2.2.6-v1.0.1`, which comes with mipwright. |
| `vocabulary` | no | A version of the CMIP7 vocabulary. Default: `2.5.11`. |

A version is used exactly as named, and must be installed
([`mipwright versions`](cli.md)). `latest` is refused. One process uses one version of each, so
run files that name different versions need a command each.

# Design

## Goals

- A new model needs no change to the core: a model package (mostly data) and recipes for the
  variables that are computed.
- A new kind of structure (ocean depth, a mesh layout) is one new module and its tests,
  with no edits to existing modules.
- A direct variable is one line (`tas: 2t`). A wrong recipe is refused before any data is read,
  with a message that names the problem and the layer it is in.
- A contributor can write a working model plugin in a day, with the conformance kit telling them
  what is missing.

## Layers

Data moves through the layers in this order, and code only imports in the same direction
(`tests/test_layers.py` enforces it):

<figure class="mw-figure">
--8<-- "i11-layers.svg"
<figcaption>The way of the data, and what each layer may import. <a href="concepts/layers.md">Layers</a>
says why.</figcaption>
</figure>

| Layer | Module | Owned by | Knows about |
|-------|--------|----------|-------------|
| Model description | `model/` | model plugin | its grids, streams (sets of files) and variables |
| Canonical form | `canonical.py` | core | nothing model- or CMIP-specific |
| Recipe | `recipe/` | user | model variable names, operations |
| Spec | `spec/` | core | what one output must look like, compiled from a table entry |
| MIP profile | `mip.py`, `mips/` | core | all that CMIP7 decides: output names, tables, vocabulary, attributes and paths ([ADR 0061](adr/0061-the-mip-profile.md)) |
| Axis kinds | `kinds/` | core or plugin | one kind of axis: finishing and checks |
| Finishing | `finish.py` | core | the fixed sequence from a result to the output |
| Edges | `runfile.py`, `stages.py`, `write.py`, `run.py`, `diagnose.py`, `status.py`, `watch.py`, `measures.py`, `compare.py`, `crosscheck.py`, `explain.py`, `record.py`, `interactive.py`, `cli.py` | core | files, run files, run records |

Next to the layers there are small modules with one job each:

| Module | Job |
|--------|-----|
| `units.py`, `timemethod.py` | the rules for units and for how a value was sampled in time |
| `region.py` | CMIP7's regions, and the cut to a latitude band |
| `provenance.py`, `summary.py`, `fingerprint.py`, `history.py` | what goes into the records: how a file was made and whether it can stay, the values, which code it was, what each run did |
| `schedule.py`, `workers.py`, `resources.py` | which file is written next and in which process, how many processes fit, and how much memory one used |
| `versions.py` | the `mipwright versions` commands, and the versions in a run file |
| `yamltext.py` | reading YAML, and finding a name that is there twice |
| `plugins.py`, `conformance.py` | finding plugins, and checking a model plugin |
| `errors.py`, `findings.py` | how a problem and the result of a check are reported |

Errors carry their layer (`[recipe] ...`, `[model] ...`) so a user knows which file to fix.

## Canonical form

The contract between readers and everything after them. Fixed names by role: `time`, `lat`/`lon`
or `cell` (with `lat_vertices`/`lon_vertices`), `level` with `positive` and `level_kind`,
the terms of a level's formula as `level_term_<name>`, `category` with a name for each. Data variables keep the model's names and carry `units`. The full
definition is the docstring of `canonical.py`; `canonical.problems()` checks it without reading
any data.

## Recipes

One expression per output over the model's variables: names, numbers, `+ - * /` and calls of
registered operations (`deaccumulate`, `scale`, `time_mean`, `weighted_time_mean`, `time_max`, `time_min`, `take_snapshots`, `time_change`,
`surface_layer`, `deepest_layer`, `layer_mean`, `at_depth`, `depth_mean`, `depth_integral`, `layer_integrals`, `weighted_depth_mean`, `at_pressure`, `above_surface`, `global_mean`, `zonal_mean`, `region_sum`, `at_least`, `across_latitudes`, `overturning`, `overturning_by_density`, `through_openings`, `regrid_mean`, `regrid_maximum`, `regrid_direction`, `direction`, `wind_speed`, `relative_humidity`, `specific_humidity`). A name is a quantity, not a
set of files: the run reads it from its only stream, or the one at the output's frequency, or
the one the recipe names (`` `NPPn@fesom_day` ``; ADR 0020). It can also be an input that the model
description makes by a recipe of its own (`derived`; ADR 0089). Units are never written:
they follow from the inputs through each operation, and finishing converts to the spec's units
or refuses. Recipes don't see the spec.

## Finishing

A fixed sequence, not user steps: for each axis of the spec, its kind finishes the canonical
data (names, values, bounds, attributes); then the variable's own attributes, cell measures and
encoding. An output for a latitude band (`30S-90S`) then keeps only the cells whose centre is in
the band (ADR 0021). Each kind brings the checks for its axis, and all checks run on the result
and again on the written file.

## Extension points

Entry point groups in `plugins.py`: models, readers, grids, kinds, operations. Built-ins
register through the same groups. A name registered twice is an error naming both plugins.
`conformance.py` checks a model plugin against these interfaces on its own files.

What works today and what comes next is on the [Status](status.md) page.

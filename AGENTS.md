# AGENTS.md

mipwright: CMORization where a model plugs in as data (model description + reader) and every output
is checked against the spec. Read docs/design.md before changing a layer's interface, and add an
ADR in docs/adr/ when you do, listed in docs/development/decisions.md under the topic it is about.
ADRs are kept as they were accepted: a later one can extend or replace part of an earlier one
(`time_mean`: 8, then 17), so where two differ, the later one holds.

## Where to look

| Task | Code | Tests |
|------|------|-------|
| Errors with the layer at fault; results of checks | `src/mipwright/errors.py`, `src/mipwright/findings.py` | their docstring examples |
| Units: CF strings, conversions, where a variable's units come from | `src/mipwright/units.py` | `tests/test_units.py` |
| A mass fraction is not taken for a mole fraction (ADR 0071) | `src/mipwright/stages.py`, `src/mipwright/units.py` | `tests/test_fractions.py` |
| Canonical form (names by role, levels) | `src/mipwright/canonical.py` | `tests/test_canonical.py` |
| Model description (YAML catalogue), readers, grid providers | `src/mipwright/model/` | `tests/test_model.py`, `tests/test_stream_reader.py`, `tests/test_stream_categories.py` |
| Recipes (expressions, units, evaluation, built-in operations) | `src/mipwright/recipe/` | `tests/test_recipe.py`, `tests/test_evaluate.py`, `tests/test_timemean.py`, `tests/test_air.py` |
| What CMIP asks for one variable (vendored tables in `mips/cmip7/data/`) | `src/mipwright/spec/` | `tests/test_spec.py` |
| Finishing: the fixed sequence and the variable checks | `src/mipwright/finish.py` | `tests/test_finish.py` |
| Time methods: how an input was sampled, against the output's `cell_methods` (ADR 0015) | `src/mipwright/timemethod.py` | `tests/test_timemethod.py` |
| Masks: a land mask from a variable of the model, applied after reading (ADR 0060) | `src/mipwright/stages.py`, `src/mipwright/model/` | `tests/test_masks.py`, `examples/awiesm3/tests/test_land_mask.py` |
| Derived inputs: an input made by a recipe of its own, also from another grid (ADR 0089) | `src/mipwright/stages.py`, `src/mipwright/model/` | `tests/test_derived_inputs.py`, `examples/awiesm3/tests/test_derived_inputs.py` |
| One output on several grids: the grid's name after `@` (ADR 0063) | `src/mipwright/mip.py`, `src/mipwright/stages.py` | `tests/test_output_grids.py` |
| Notes: what the model description adds to CMIP's description in the file's `comment` (ADR 0077) | `src/mipwright/model/`, `src/mipwright/finish.py` | `tests/test_model.py`, `examples/awiesm3/tests/test_sea_ice.py` |
| Regions: the cut to a latitude band (ADR 0021) | `src/mipwright/region.py` | `tests/test_region.py` |
| Axis kinds (claims, finishing and checks per kind; built-ins registered in pyproject) | `src/mipwright/kinds/` | `tests/test_kinds.py`, `tests/test_formula_levels.py`, `examples/awiesm3/tests/test_over_the_depth.py` |
| Transports across latitudes: a grid's paths, openings and place of cells, and the operations that follow them (ADR 0086, 0090) | `src/mipwright/canonical.py`, `src/mipwright/recipe/operations.py`, `examples/awiesm3/src/awiesm3/fesom_paths.py` | `tests/test_across_latitudes.py`, `tests/test_overturning_by_density.py`, `examples/awiesm3/tests/test_transports.py` |
| Plugins (entry point groups) | `src/mipwright/plugins.py` | `tests/test_plugins.py` |
| Conformance kit: what every model plugin must do (guide: `docs/plugin/`) | `src/mipwright/conformance.py` | `tests/test_conformance.py`, `examples/*/tests/test_conformance.py` |
| The MIP profile: all that one MIP era decides, such as names, attributes and paths (ADR 0061) | `src/mipwright/mip.py`, `src/mipwright/mips/cmip7/profile.py` | `tests/test_layers.py`, `tests/test_mip_profile.py` |
| CMIP7 vocabularies (esgvoc, the only importer) | `src/mipwright/mips/cmip7/vocab.py` | `tests/test_write.py`, `tests/test_versions.py` |
| Choosing the tables and the vocabulary, `mipwright versions` (ADR 0024) | `src/mipwright/versions.py`, `src/mipwright/mips/cmip7/versions.py`, `src/mipwright/mips/cmip7/tables_install.py`, `src/mipwright/mips/cmip7/vocab.py` | `tests/test_versions.py` |
| Moving to newer tables or another vocabulary, for good or for the weekly test | `scripts/move_versions.py`, `.github/workflows/newest.yml` | `tests/test_move_versions.py` |
| Reading YAML: a name that is there twice is a problem (ADR 0065) | `src/mipwright/yamltext.py` | `tests/test_yamltext.py` |
| The run file: its keys and the checks on them | `src/mipwright/runfile.py` | `tests/test_docs_reference.py`, `examples/awiesm3/tests/test_run.py` |
| The stages of one output, from its recipe to the finished dataset; `run` and `diagnose` share them (ADR 0012) | `src/mipwright/stages.py` | `tests/test_read_stage.py`, `tests/test_years.py`, `tests/test_streams.py`, `tests/test_averaging_order.py` |
| Running a run file (`mipwright run`): preparing, writing, side by side, the report | `src/mipwright/run.py` | `examples/awiesm3/tests/test_run.py`, `examples/awiesm3/tests/test_several_files.py` |
| How a file was made (the run record), and whether one that is there can stay (ADRs 0032, 0033, 0048) | `src/mipwright/provenance.py` | `examples/awiesm3/tests/test_run.py` |
| The command line: a function per command, read by Cyclopts | `src/mipwright/cli.py` | `tests/test_cli.py` |
| What each run did, failures included, and whether it was killed (ADRs 0034, 0046) | `src/mipwright/history.py` | `examples/awiesm3/tests/test_run.py` |
| Files side by side: lanes, the order of the work, memory used (ADR 0044); how many fit, a second try after a kill (ADR 0045) | `src/mipwright/schedule.py`, `src/mipwright/workers.py`, `src/mipwright/resources.py` | `tests/test_schedule.py`, `tests/test_resources.py`, `examples/awiesm3/tests/test_several_files.py` |
| Which code made a file: a hash of the source and the commit (ADR 0032) | `src/mipwright/fingerprint.py` | `tests/test_fingerprint.py` |
| Diagnosing a run file (every stage, nothing written), several outputs at a time | `src/mipwright/diagnose.py` | `examples/awiesm3/tests/test_diagnose.py` |
| What CMIP asks for in one output, next to its recipe and the model's variables | `src/mipwright/explain.py` | `examples/awiesm3/tests/test_explain.py` |
| One output step by step on open datasets: `Workbench` and `ds.mip` (ADR 0051) | `src/mipwright/interactive.py` | `tests/test_interactive.py`, `examples/awiesm3/tests/test_interactive.py` |
| How far a run file is: done, running, out of date, failed, missing (ADRs 0036, 0043, 0046) | `src/mipwright/status.py` | `examples/awiesm3/tests/test_status.py` |
| The full screen of `mipwright watch`: what `status` finds, kept up to date (Textual, the extra `tui`) | `src/mipwright/watch.py` | `tests/test_watch.py` |
| What differs between two versions, and by how much (ADR 0037) | `src/mipwright/compare.py` | `examples/awiesm3/tests/test_compare.py` |
| Whether related outputs fit together, such as a monthly mean and its days (ADR 0047) | `src/mipwright/crosscheck.py` | `tests/test_crosscheck.py` |
| The run record of a file, found by its `tracking_id` | `src/mipwright/record.py` | `examples/awiesm3/tests/test_record.py` |
| Writing: identity, global attributes, DRS paths, checked atomic write | `src/mipwright/write.py` | `tests/test_write.py` |
| Mean, minimum and maximum of each output, seen while it is written (ADR 0035) | `src/mipwright/summary.py` | `tests/test_summary.py` |
| Which cell areas and volumes the written files name and nobody wrote (ADR 0064) | `src/mipwright/measures.py` | `tests/test_measures.py` |
| What the official CMIP7 checker says (`KNOWN` starts empty) | | `examples/awiesm3/tests/test_official_checker*.py`; the ocean's share `ocean_checker.py` |
| Which layer may import which | `tests/test_layers.py` | |
| Core names no model (awi, xios, time_counter...) | | `tests/test_no_model_code.py` |
| Quick start: made-up model output, run file and recipes | `examples/quickstart/`, `docs/quickstart.md` | `examples/awiesm3/tests/test_quickstart.py` |
| The page "Explore an output": what mipwright says about each output, made when the site is built | `scripts/docs_outputs.py`, `docs/explore.md`, `docs/javascripts/explore.js` | `examples/awiesm3/tests/test_docs_outputs.py` |
| Example model package: AWI-ESM3 description, recipes, readers for XIOS and LPJ-GUESS | `examples/awiesm3/src/awiesm3/` | `examples/awiesm3/tests/` |

## Commands

```sh
uv sync
uv run mipwright versions install  # once: the CMIP7 vocabulary and descriptions
uv run pytest tests src            # while editing: the core and its docstring examples, seconds
uv run pytest -n 8 --dist loadfile # everything, eight files at a time: before every commit
uv run pre-commit run --all-files  # ruff check, ruff format --check, ty
uv run python scripts/docs_outputs.py  # before the next one: the data of docs/explore.md
uv run --group docs zensical build --strict  # after a change in docs/: a broken link fails it
```

Run `uv run pre-commit install` once per clone and NEVER commit with `--no-verify`.

## Rules

- NEVER push to `main`, it is protected: work on a branch and open a pull request. Its checks have to pass.
- NEVER import against the layer direction; when `tests/test_layers.py` fails, move the code,
  don't widen `ALLOWED` without an ADR.
- NEVER import from `mips/` or branch on a MIP era in core code: ask the profile (`mip.active()`, ADR 0061).
- NEVER branch on a model or a layout in core code. A model difference goes in its reader or
  description; a structural one is an axis kind.
- ALWAYS raise `MipwrightError` with the layer at fault, and report every problem found, not the first.
- Checks and canonical validation read attributes, dimensions and coordinates only, never a data
  variable's values.
- ALWAYS sort what you iterate over (sets, keys, entry points).
- Every public class and function has a docstring; public types have a runnable example
  (doctests run with the tests).
- NEVER port domain code from other CMORization tools: reuse their lessons as tests.
- Warnings are errors in tests; fix the cause.
- NEVER add an entry to `KNOWN` in the official checker test to make a new finding pass: fix
  the cause, and add a mipwright check that catches it too. An entry needs its reason.

- ALWAYS update the docs in the same pull request as the code: `docs/development/docs.md` says which
  pages and pictures a change touches. `tests/test_docs_in_step.py` finds only part of it.

## Writing

Commit messages, docs and comments: short plain prose for readers who haven't seen our
conversation. No "generated by" or Co-Authored-By lines. Plans and notes stay out of the repo.

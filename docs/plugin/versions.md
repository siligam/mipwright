# When mipwright changes

Your plugin is a package of its own, and mipwright goes on changing after you have written it. This page
says what you can build on, and how to move to a new version.

## What you can build on

- the entry point groups, the interfaces and the helpers on the [Python page](../reference/python.md);
- the keys of the [model description](../reference/model-description.md) and the [run file](../reference/run-file.md),
  and the [recipe language](../reference/recipes.md);
- the names of the [canonical form](../reference/canonical-form.md).

Everything else in the package is internal. If your plugin needs something that isn't on those pages,
[open an issue](https://github.com/siligam/mipwright/issues) instead of importing it.

While the version starts with 0, these can change too, but only in a new minor version (0.16 to 0.17), and
the [changelog](https://github.com/siligam/mipwright/blob/main/CHANGELOG.md) says what you have to do. A
patch version (0.16.0 to 0.16.1) never asks you to change anything.

## Your plugin's own version

Your plugin's version number is independent of mipwright's. Raise it when the plugin changes, not because
mipwright has a new release. The run record names both, so you can always see which two made a file.
As with mipwright, a new number makes the files you already have count as out of date.

The example in mipwright's repository has the same number as mipwright only because the two are released
together.

## Moving to a new version

A plugin asks for one version of mipwright, so nothing changes until you decide it does:

```toml title="pyproject.toml"
[tool.uv.sources]
mipwright = { git = "https://github.com/siligam/mipwright", tag = "v0.16.0" }
```

1. Finish the outputs you are writing. Files made by another version count as
   [out of date](../using/running.md#after-a-failure), so don't change it in the middle of a set.
2. Read "What you may have to change" in the changelog, for every version in between.
3. Change the tag, then run `uv sync` and `uv run pytest`. The conformance kit comes with mipwright, so
   your tests now check what the new version expects.
4. Run `mipwright diagnose` on real output, and give the next run a new `output.version`.
5. Write a few outputs and compare them with the old ones, using
   [`mipwright compare`](../using/comparing.md#what-changed-between-two-versions).

Most changes show up in step 3, before any real file is read. For example, each grid has to give its
`nominal_resolution`. A plugin written before that was so doesn't load, and the message says what to add
and where:

```
[model] model 'mymodel': 1 problem
  - grids.atmosphere.nominal_resolution: missing
```

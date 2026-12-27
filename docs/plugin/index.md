# Adding your model

mipwright has no model in it. Everything it knows about a model comes from a **plugin**: a small
Python package, mostly YAML, with one piece of code that reads the model's files. This guide
builds one, step by step, for a real model.

## The example: AWI-ESM3

AWI-ESM3 couples the OpenIFS atmosphere with the FESOM2 ocean and sea ice, and REcoM's
biogeochemistry runs inside FESOM. These three write their output through XIOS, and LPJ-GUESS, the
vegetation model, writes text tables. The atmosphere
writes on a regular grid that XIOS remapped, except the daily extremes, which stay on the
native grid. The vegetation model runs on that native grid too. The ocean writes on FESOM's
unstructured mesh. So one plugin has to deal with three
grids, files from hourly to monthly, accumulated fields and units that aren't CF. That covers most
of what you'll meet in your own model.

The finished plugin is `examples/awiesm3` in the repository. The snippets and outputs on these
pages come from it, run on a small sample laid out like the real files. Only the files
to start from in step 1 are for a model of your own, `mymodel`.

## What you write

| File | What it holds | Who knows it best |
|------|---------------|-------------------|
| `pyproject.toml` | the package and its entry points | plugin author |
| `model.yaml` | what the model writes: grids, streams, variables, units facts | model expert |
| `reader.py` | the model's files to mipwright's canonical form | plugin author |
| `recipes.yaml` | one expression per CMIP7 output | scientist |
| `run.yaml` | one run: who made it, where the files are, which years | whoever runs it |
| `tests/` | small files laid out like the model's, and the conformance test | plugin author |

Only `reader.py` is real code, and a model with an unusual grid adds a grid provider next to it.
The rest is data, so the people who know the model can read and check it.

## Where it lives, and who looks after it

Keep your plugin in a repository of its own, wherever your group keeps its code. It doesn't have to be
public, and nothing has to change in mipwright: once the package is installed, mipwright finds it.

| Who | Looks after |
|---|---|
| mipwright | the framework, what CMIP7 asks for, the conformance kit and these pages |
| your group | the reader, the model description, the recipes, and whether the values are right |

The line is drawn there because only people who know the model can say what a variable means, which
sign it has, or whether it is a mean or a snapshot. mipwright's checks find many mistakes, but not all of
those. That is also why each plugin stays with the group that knows the model, and not in mipwright's
repository.

Have you written one? [Open an issue](https://github.com/siligam/mipwright/issues) with the model, a link and
someone to contact, and we'll list it here, so that others with the same model can find it.

`examples/awiesm3` is there because this guide and mipwright's own tests use it. It is an example, not an
official plugin of AWI.

If something in mipwright stops you, such as a kind of axis it doesn't know,
[open an issue](https://github.com/siligam/mipwright/issues). That part belongs in mipwright.

## How it goes

You won't get a plugin right on the first try, and you don't have to. mipwright gives you two
checks that tell you what's wrong and where. The **conformance kit** runs in your tests on small
files and takes seconds. `mipwright diagnose` then runs on the real output, where it lives. You
go round this loop until both are clean:

<figure class="mw-figure">
--8<-- "i12-plugin-loop.svg"
<figcaption>Write, check on small files, check on the real output, fix. Every problem says in
brackets which part is at fault, so you know which file to open.</figcaption>
</figure>

Before the first step, [look at the output](output.md): it says what neither check can find. You need
mipwright for some of it, so [install it](../using/index.md#install-it) first.

The guide follows the loop:

1. [A package with entry points](package.md): how mipwright finds your plugin.
2. [Describing the model](model.md): `model.yaml`, the facts about what the model writes.
3. [The reader](reader.md): from the model's files to canonical form.
4. [Recipes and reviews](recipes.md): the science, and the things files can't tell.
5. [Test files and the conformance kit](testing.md): the fast half of the loop.
6. [The first real run](first-run.md): `mipwright diagnose` on real output, then `mipwright run`.

Later, [When mipwright changes](versions.md) says how to move the plugin to a new version.

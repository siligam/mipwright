# Keeping the docs in step

A new feature gets its own page or section, because that is what you have in mind while you write it.
The other places are easily forgotten: the overview, the picture, the example that shows an old
version. So a pull request that changes what people see also changes every page that shows it.

## What a change touches

| You changed | Look at |
|---|---|
| a command or an option | [Command line](../reference/cli.md), the page in [Using mipwright](../using/index.md) that needs it, the command tables on that page and in `README.md`, [The first real run](../plugin/first-run.md) |
| a module | the tables in [Design](../design.md) and `AGENTS.md`, `tests/test_layers.py`, the picture in [Layers](../concepts/layers.md) |
| a stage, or its order | [The journey of one output](../journey.md), [Reading a diagnose report](../using/diagnose.md), the stages picture (`i3`) |
| AWI-ESM3's recipes | how many there are, on [Status](../status.md) and in [Recipes](../plugin/recipes.md), and the made-up files of the tests in `examples/awiesm3/tests/` |
| an axis kind's module | its first sentence, which [Explore an output](../explore.md) shows |
| a run file key | [Run file](../reference/run-file.md), [The run file](../using/run-file.md), every example run file |
| a key of the model description | [Model description](../reference/model-description.md), [Describing the model](../plugin/model.md), the picture there (`i5`) |
| an entry in the run record or the history | [The run record](../using/records.md), the record in [the journey](../journey.md) |
| an operation or an axis kind | [Recipes](../reference/recipes.md) or [Axis kinds](../concepts/axis-kinds.md) with its picture (`i8`), the list of names in [step 1 of the plugin guide](../plugin/package.md) |
| a message | [When mipwright says no](../using/refusals.md), and every page that shows it: search for its words |
| what mipwright can or can't do | [Status](../status.md), and [Why mipwright](../why.md) if it is a reason to use it |
| what one layer expects from another | a [decision record](index.md#when-to-write-a-decision-record) |
| a new decision record | [Decisions](decisions.md), under its topic |
| the version of the vocabulary or the tables that mipwright is tested with | nothing by hand: `scripts/move_versions.py` changes the data, the checksums and every number ([how](tests.md#newer-tables-and-vocabularies)). Then read [Tables and vocabulary versions](../using/run-file.md#tables-and-vocabulary-versions), whose example also names other versions |
| what a word means, or a new word readers may not know | `includes/glossary.md`, for the tooltips |
| anything a user notices | `CHANGELOG.md` |

The pictures are in `docs/assets/`. Each has a description in its `<desc>`, for people who can't see it.
Change that too.

## What the tests find

`tests/test_docs_reference.py` compares the reference pages with the code, and `tests/test_docs_overturning.py` the numbers on [The overturning, with small numbers](../concepts/overturning.md). It also fails if a decision
record is missing from [Decisions](decisions.md), is there twice or is out of order, but it can't tell whether the topic is right.

`tests/test_docs_in_step.py` fails if

- a command is missing from the guide or from `README.md`;
- a module is missing from [Design](../design.md) or `AGENTS.md`;
- `AGENTS.md` names a file that isn't there;
- an example run file on any page doesn't load;
- an entry of the run record isn't explained in [The run record](../using/records.md);
- a link in a picture goes nowhere;
- a word in the glossary is on no page.

[Explore an output](../explore.md) has no list to keep up to date. `scripts/docs_outputs.py` asks mipwright about every
output each time the site is built, and the build fails if it can't. To see the page while writing, run
`uv run python scripts/docs_outputs.py` once before `zensical serve`. Its tests are in
`examples/awiesm3/tests/test_docs_outputs.py`.

`examples/awiesm3/tests/test_quickstart.py` runs the [quick start](../quickstart.md) and compares what is
printed with the page.

No test knows whether a sentence or a picture is still right. For those there is the table above, and
the questions in the pull request.

## Before a release

Read these from start to end, next to what `CHANGELOG.md` says is new: [Home](../index.md),
[Why mipwright](../why.md), [The journey of one output](../journey.md), [Using mipwright](../using/index.md),
[The first real run](../plugin/first-run.md), [Design](../design.md) and [Status](../status.md). Look at the
pictures on them as well.

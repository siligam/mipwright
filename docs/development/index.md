# Working on mipwright

This section is for changing the core. To add a model you don't need it: a model is a package of
its own ([Adding your model](../plugin/index.md)).

## Set up

You need [uv](https://docs.astral.sh/uv/), which also installs the right Python.

```sh
uv sync
uv run mipwright versions install   # once: vocabulary and descriptions, needs network
uv run pre-commit install           # once per clone: ruff and ty before every commit
uv run pytest -n 8 --dist loadfile  # tests, and the examples in docstrings
```

To see the documentation while you write it, run `uv run --group docs zensical serve`.

## Where a change goes

| You want to | Change | Start with |
|---|---|---|
| read a new model | nothing here: write a plugin | [Adding your model](../plugin/index.md) |
| compute something recipes can't say | an operation | [A new operation](new-operation.md) |
| write an axis no kind takes | an axis kind | [A new axis kind](new-axis-kind.md) |
| know what stands between mipwright and an output | nothing yet | [Status](../status.md) |
| understand why something is the way it is | nothing | [Decisions](decisions.md) |

## The rules, and why

**The core never names a model.** Not in a name, not in a branch, not in a string. A difference
between models goes into a reader or a model description. Once the core knows one model, every
later model adds another `if`.

**Imports go one way.** Each layer may import only the ones listed for it in
`tests/test_layers.py`. When that test fails, move the code. Adding to the list is a design change
and needs a [decision record](#when-to-write-a-decision-record).

**Every error says who can fix it, and lists everything wrong.** Raise `MipwrightError` with the
layer at fault. A run on a cluster can wait hours for a job, so one error per try is expensive.

**Checks never read the data.** They look at names, attributes, dimensions and coordinates. That
keeps them cheap enough to run on every file, every time, whatever its size. What `run` sees while it writes
the values can lead to a warning, never to a failed check ([ADR 0059](../adr/0059-values-where-there-should-be-none.md)).

**Never fill in what you don't know.** If a cell's corners or a mean's interval are missing, refuse.
Where mipwright does assume something, it says so in the report and in the run record.

**Sort what you iterate over.** Sets and entry points have no fixed order. The same input should
give the same messages and the same files every time.

**A finding of the official checker is fixed, not listed.** The checker test has a list of known
findings, `KNOWN`, and it is empty. The only accepted ones are the two on latitude bands
([ADR 0021](../adr/0021-regions.md)). Fix the cause, and add a check to mipwright that would have
caught it.

**Code and documentation change together.** A pull request that changes what people see also changes
every page and picture that shows it. [Keeping the docs in step](docs.md) says which ones.

**Warnings are errors in the tests.** Fix the cause instead of silencing it.

Every public class and function has a docstring, and public types have an example in it that runs
with the tests. `AGENTS.md` holds the same rules in short form, with a table of which file does
what.

## When to write a decision record

When you change what one layer expects from another, or turn down an option someone will suggest
again. Copy the shape of an existing one: context, decision, what was rejected, consequences. Half
a page is normal.

Then add it to [Decisions](decisions.md), under the topic it is about, in the order of the numbers. If
none fits, add a topic.

## Releases

[Making a release](releasing.md) has the steps.

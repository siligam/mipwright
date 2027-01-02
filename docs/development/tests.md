# What the tests protect

mipwright makes a few promises: a new model needs no change to the core, a recipe can't go wrong
quietly, the files pass the official checker. Each promise has a test that fails when it is
broken.

<figure class="mw-figure">
--8<-- "i16-promises.svg"
<figcaption>From the inside out: tests of the core's own rules, tests of a plugin on small files
laid out like its model's, and tests of the files that come out.</figcaption>
</figure>

## Running them

```sh
uv run pytest tests src                    # the core alone, while you edit: seconds
uv run pytest -n 8 --dist loadfile         # everything, eight test files at a time
uv run pytest tests/test_kinds.py -k depth # one part
uv run pre-commit run --all-files          # ruff and ty
```

`--dist loadfile` keeps each file's tests together, so files that several of them share are made
once. Eight at a time need about 6 GB, 4 of them in `/tmp`; take fewer on a smaller computer.
Plain `uv run pytest` runs the same tests one after another.

No run is shorter than its slowest file. So tests that share a slow setup are spread over a few files, such
as `test_subdaily.py` and `test_subdaily_others.py`.

A test that takes longer than ten minutes, its setup included, is stopped and fails with the place
where it hung (`timeout` in `pyproject.toml`). To look around in a debugger for longer, add
`--timeout 0`.

CI runs all of this on every push to `main` and on every pull request (`.github/workflows/ci.yml`).
It shares the test files between three machines, because one takes seven to eleven minutes: `--part 2/3` runs every third file by name, beginning with
the second. Together the parts are all tests, and a new test file needs no entry anywhere.

To see which lines of the core no test reaches, add `--cov` to the command for everything. CI does
this too and puts the table in the summary of each run. No percentage is required: use the table to
find a check or a refusal that nothing tests.

The tests of the official checker write files at real grid sizes and are among the slowest. If
tests say that the vocabulary isn't installed or that the descriptions are missing, run
`uv run mipwright versions install`.

## Newer tables and vocabularies

mipwright is tested with one version of the CMIP7 tables and one of the vocabulary ([ADR 0024](../adr/0024-choosing-table-and-vocabulary-versions.md)).
Every Monday, `.github/workflows/newest.yml` runs all tests with the newest of both and with the newest esgvoc. It commits nothing. If it
fails, a release upstream has changed something that mipwright relies on. The run's summary lists what is different, and marks the outputs that
AWI-ESM3 has a recipe for.

The same script moves mipwright to the newest versions for good:

```sh
uv run python scripts/move_versions.py
```

It installs them, replaces the packaged tables, and changes the numbers and checksums in the code, the tests and the docs. Then:

1. Run the tests. After new tables, some fail because CMIP asks for something else, such as the count on [Status](../status.md). Change what
   they expect only after you have seen the reason in the script's list.
2. For each marked output, ask whether the recipe still gives what CMIP describes. No test can know that.
3. Write the new versions into the changelog.

## Writing one

- **Test through the front door.** Most tests of a recipe or a kind start from a small canonical
  dataset (`canonical_data` in `tests/helpers.py`) and look at the finished output.
- **Prove that no data is read.** The `no_reads` fixture is an array that fails when anyone asks for
  its values. Give it to a new check.
- **Check the message too.** A refusal is part of what users see, so tests match its text.
- **Let Hypothesis look for the odd case.** Some rules hold for any input: a mean lies between the
  lowest and the highest value, and chunks don't change it. `tests/test_timemean.py` states such
  rules, and [Hypothesis](https://hypothesis.readthedocs.io) makes up the data and cuts a failure
  down to a small example. Turn that example into a test of its own.
- **Give a mistake its own test.** When a real run shows a problem, write the test that would have
  caught it first, then fix it.

## Real output

Test files have a model's layout but not its size or its surprises. A change to reading, finishing
or writing should also run on real output before it is called done: `mipwright diagnose`, then
`mipwright run`, then the official checker on the result.

# 51. An output can be made step by step in Python, and only a run writes files

Status: accepted, 2026-12-26 (the names are experimental)

Context: `mipwright run` goes from the model's files to a CMIP7 file in one go. Someone who writes a recipe or gets to
know a model wants to stop on the way: look at the values, try something, and ask what is still missing. Until now that
took many internal calls. A Python copy of the commands wouldn't help, because it only repeats the command line. What
helps is data that goes in and comes out, so that it can be combined with one's own code.

Decision: a module `mipwright.interactive` with two halves, split by what they know.

- `Workbench` knows the model. `read` gives the canonical form, `make` evaluates a recipe.
- `ds.mip`, an xarray accessor, knows only CMIP. `check` says how far a dataset is from an output, and `view` shows a
  canonical one as CMIP wants it. It works on any dataset, also one that mipwright didn't make.

Three rules:

- **The same steps as a run.** Both halves call the stages and the finishing that `run` calls. There is no second
  way to make an output, and a test compares the results.
- **No view of a model's own output.** The CMIP tables know names and units, but not that a flux counts downwards or is
  summed over an hour. New names alone would make such data look right. So `view` takes only the canonical form.
- **Only a run writes files.** Each file has a record of its inputs and its recipe. For a dataset that someone may have
  changed in between, nobody can say that any more.

The accessor keeps no state, because xarray makes a new one for each new dataset. It doesn't trust the dataset to tell
its story either: xarray keeps attributes in calculations, so after `x * 2` the units say what they said before.

Rejected:

- One object that does everything, with the identity and the output path from the start. That is the run file again, and
  it can't check a dataset from elsewhere.
- An accessor alone. It would need the model's facts as arguments in every call.

Consequences:

- A good report means that the dataset looks as CMIP asks. It can't mean that the values are right, and it says so.
- `check` doesn't know the model, so it can't tell that levels or years are missing at an end. It names the grid's axis
  for generic levels (`olevel`) itself, as long as only one of the possible ones can be written.
- `read` takes files, because readers do. A dataset that is already open can be checked but not read.

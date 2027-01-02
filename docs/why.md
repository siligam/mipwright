# Why mipwright

## The job

A climate model run ends with a directory of files written the model's way. The 2 m temperature
is called `2t`, time is `time_counter`, units come in brackets (`[mmol/m3]`), the ocean lives on
a triangular mesh, and a radiation field is summed over every hour of the month.

CMIP asks for something precise. Each file holds one output, with a set name, units, axes, bounds,
attributes and a file path that its vocabularies allow, and the official checker reads every
file. Getting from the model's files to CMIP's is called CMORization, after CMOR, the library
that has long been used for it.

## Where it usually hurts

The usual way is to describe each output as a list of steps: open the files, pick a variable,
combine, average, convert units, rename, add attributes, save. That works for the first model.

The second model has different names, grids and time stamps, so the steps grow branches for
each model. The model expert, the scientist and the person who knows CMIP all edit the same list,
and the order of the steps is one more thing that can be wrong. Adding a model means changing the
pipeline everyone shares.

## The turn: the steps are fixed, a model is data

mipwright has no pipeline for you to write. Every output goes through the same stages, in the
same order. What is different from model to model is written down as facts, by the person who
knows them, and kept apart from the science and from what CMIP asks for.

<figure class="mw-figure">
--8<-- "i2-owners.svg"
<figcaption>Four owners, four files. Each one says only what its owner knows, and the last line
of each card is what keeps a new model from needing a change to the core.</figcaption>
</figure>

**The model expert** describes what the model writes: its grids, the sets of files it writes
(streams), and its variables. Some facts are not in the files, and they go here too: that a
field is summed over each one-hour model step, or that a unit string needs correcting, with the
reason. A small reader turns the model's files into one common layout, the *canonical form*, so
nothing after it needs to know which model it came from.

**The scientist** writes one expression per output, over the model's variables. A direct
variable is just its name. A computed one reads like the science:

```yaml title="recipes.yaml"
atmos.tas.tavg-h2m-hxy-u.mon.glb: "`2t`"
atmos.rsut.tavg-u-hxy-u.mon.glb: deaccumulate(tisr - tsr)
ocnBgchem.intpp.tavg-u-hxy-sea.mon.glb: NPPn + NPPd
```

There are no units in a recipe. They follow from the model's facts through each operation:
`tisr` and `tsr` are in J m⁻², summed over one hour, so `deaccumulate` gives W m⁻², which is
what CMIP asks for `rsut`.

**Whoever runs it** writes a run file: who made the data, where the files are, which years and
which outputs. It says nothing about any single output.

**The mipwright core** knows what CMIP asks for each output, from the data request, the CMOR
tables and the CMIP7 vocabularies. It finishes each axis with an *axis kind* (time, a lat/lon
plane, mesh cells, depth in the ocean and the soil, pressure levels, the atmosphere's model levels, classes of density, layers between two pressures of the sea water, a latitude alone, names such as land use types and ocean basins, a scalar), and each kind brings the checks for
its axis. The core never names a model; a test fails if its code does.

## Mistakes stop early, and in the right place

Because the order is fixed, mipwright can check a great deal before it reads any data, and it
tells you which file to fix.

<figure class="mw-figure">
--8<-- "i3-stages.svg"
<figcaption>Every output goes through the same stages. A recipe that doesn't fit the model, a
missing file or a wrong identity is found before any data is read.</figcaption>
</figure>

`mipwright diagnose` runs the stages on your real input and writes nothing. It doesn't stop at
the first problem: it goes on with every stage it can, and reports everything in one pass. Each
problem names its layer, such as `[recipe]` or `[model]`, so you know which file to open.

`mipwright run` runs the same stages and then writes. The checks run on the result in memory and
again on the file as written. Where mipwright had to assume something, such as how a field was
sampled in time when neither the files nor the model description say, the assumption is written
into the output's run record, so it can be reviewed rather than hidden.

## What you get

- **A new model is a plugin, not a change to the core.** Its names, grids and file
  layout stay in the plugin, and the same code runs for every model.
- **One line per output.** The science is visible, and nothing else is in the way.
- **Checked files.** Every output is checked by mipwright and is meant to pass the official CMIP7
  checker.
- **A record of every decision.** Which files were read, which units were converted, what was
  assumed, and which code made the file.
- **Numbers for a person to look at.** No check knows that a flux has the wrong sign. So each run
  ends with the mean, minimum and maximum of every output.
- **Runs you can continue and compare.** After a failure, mipwright writes only what is missing. After
  a change, it says which outputs are different, and by how much.
- **Outputs that are checked against each other.** A monthly mean has to be the mean of its daily values. mipwright
  checks that, also in files that other tools have written.

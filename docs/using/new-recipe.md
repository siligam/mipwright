# From an output to its recipe

You want an output that has no recipe yet. CMIP7 says what the output is, your model has its own
variables, and the recipe is what lies between the two. This page is about finding it. How a recipe is
written, with every operation and rule, is in [Writing recipes](recipes.md).

Finding a recipe takes four steps: read what CMIP asks for, look at what the model has, bridge the gap,
and check. We go through them with `phyc`, the carbon in phytoplankton, and then look at two outputs
that are less simple.

## 1. Read what CMIP asks for

Start with the [branded name](../reference/recipes.md#the-branded-name),
`ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb`. It says a lot already: a monthly (`mon`) time mean (`tavg`)
on the ocean's levels (`ol`), for the whole globe (`glb`).

The rest is in the CMIP7 tables and the data request. `explain` shows both:

```console
$ mipwright explain ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb
ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb

CMIP asks for (tables DR-1.2.2.6-v1.0.1)
  long name      Phytoplankton Carbon Concentration
  standard name  mole_concentration_of_phytoplankton_expressed_as_carbon_in_sea_water
  units          mol m-3
  cell methods   area: mean where sea time: mean
  positive       -
  dimensions     longitude, latitude, olevel, time
  description    sum of phytoplankton carbon component concentrations.  In most (all?)
                 cases this is the sum of phycdiat and phycmisc (i.e., "Diatom Carbon
                 Concentration" and "Non-Diatom Phytoplankton Carbon Concentration"
```

The lines to look at are:

| Line | What it tells you |
|---|---|
| `units` | what kind of quantity: an amount, a mass, a rate |
| `cell methods` | a mean, a maximum or a snapshot |
| `positive` | for a flux, which direction counts as positive; it is for the recipe and isn't written into the file |
| `description` | what belongs in it; mipwright writes this into the output's `comment`, with the model's [note](../plugin/model.md#a-note-for-users-of-the-file) behind it if there is one |

Read the description closely. Often it nearly is the recipe.

## 2. Look at what the model has

Give `explain` your [run file](run-file.md) as well, and below CMIP's side it shows your recipe, if there is
one, and every variable the model has:

```console
$ mipwright explain ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb run.yaml
...
Your recipe
  - (none yet)

awiesm3-lr has (every variable, not a suggestion)
  fesom_2d_day         day  ssh
  fesom_day            day  DOC [mmol m-3], DetC [mmol m-3], HetC [mmol m-3],
                            NPPd [mmol m-2 d-1], NPPn [mmol m-2 d-1], Zoo2C [mmol m-3],
                            Zoo3C [mmol m-3], idetz2c [mmol m-3]
  fesom_day_sfc        day  CO3 [mol m-3], DiaC [mmol m-3], DiaChl [mg m-3],
                            O2 [mmol m-3], PhyC [mmol m-3], PhyChl [mg m-3], pH [1]
  fesom_ice_day        day  a_ice [1]
  fesom_mon            mon  CO2f [mmol m-2 d-1], DFe [umol m-3], DIC [mmol m-3],
                            DiaC [mmol m-3], DiaChl [mg m-3], NNAd [mmol m-2 d-1],
                            NNAn [mmol m-2 d-1], NPPd [mmol m-2 d-1],
                            NPPd3D [mmol m-3 d-1], NPPn [mmol m-2 d-1],
                            NPPn3D [mmol m-3 d-1], PhyC [mmol m-3], PhyChl [mg m-3],
                            hnode
  ...
```

It lists them all on purpose, in the same order for every output. Which ones belong in the recipe is for you to
decide, because a name or a frequency that fits doesn't say what a variable holds.

They come from the [model description](../reference/model-description.md), a YAML file in the plugin, where a
comment may say more. In [AWI-ESM3's](https://github.com/siligam/mipwright/blob/main/examples/awiesm3/src/awiesm3/model.yaml),
two are about carbon in phytoplankton:

```yaml title="model.yaml"
PhyC:  # carbon in small phytoplankton
  streams: [fesom_mon, fesom_day_sfc]
DiaC:  # carbon in diatoms
  streams: [fesom_mon, fesom_day_sfc]
```

`fesom_mon` has monthly files, so nothing has to be averaged. If a variable is in the model's files but not
in the description, it has to be [added there](../plugin/model.md) first. For AWI-ESM3, that takes
[a clone](index.md#to-change-awi-esm3s-plugin).

Don't go by the name alone. `PhyC` looks like `phyc`, but it is only the small phytoplankton.
The model's documentation, or someone who works on that part of the model, knows what a variable
really holds.

## 3. Bridge the gap

Put the two next to each other and ask what is different. There are only a few answers:

<figure class="mw-figure">
--8<-- "i20-output-to-recipe.svg"
<figcaption>What can lie between the model's variable and CMIP's output, and what to write for it.
More than one can be true. Then start inside with the quantity, and put the time around
it.</figcaption>
</figure>

For `phyc`, the model splits what CMIP wants as one sum:

```yaml title="recipes.yaml"
ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb: PhyC + DiaC
```

The model writes `mmol m-3` and CMIP wants `mol m-3`. That is not a gap: mipwright
[converts units](recipes.md#units-flow-up) by itself, so there is no `/ 1000` in the recipe.

Sometimes there is no recipe. If the model doesn't simulate the quantity, or wrote only snapshots for an
output that is a mean, no expression can repair that. Leave the output out.

## 4. Check it

`mipwright diagnose run.yaml --only ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb` tries the recipe on the real
files, before anything is written. It finds a lot: names that don't exist, units that can't become
CMIP's, a time average that is missing.

It can't know what you meant. This recipe is wrong, because the diatoms are missing:

```yaml title="recipes.yaml"
ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb: PhyC
```

And `diagnose` says `ok`. The variable exists, its units convert, and it is a monthly mean. A
part of a sum looks just like the whole.

So the last check is yours. `explain` puts CMIP's description and your recipe on one screen:

```console
$ mipwright explain ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb run.yaml
...
  description    sum of phytoplankton carbon component concentrations.  In most (all?)
                 cases this is the sum of phycdiat and phycmisc (i.e., "Diatom Carbon
                 Concentration" and "Non-Diatom Phytoplankton Carbon Concentration"

Your recipe
  PhyC
...
```

CMIP wants a sum of two, and the recipe has one of them. With `PhyC + DiaC`, every word holds. For your own
recipe:

- **Read the description word by word.** Does all of it hold for the recipe?
- **Look at the values.** After a test run of a few months, `run` prints each output's
  [mean, minimum and maximum](running.md#look-at-the-values). Is that the size and the sign you expect?
- **Ask someone who knows the model** to read the line. It is one line, so this is quick. For all the recipes of
  a model at once, there is [`definition_review`](../plugin/recipes.md#definitions).
- **Write down why,** in a comment above the recipe, if the reason isn't obvious: where a number comes
  from, or why this variable and not the other one. What users of the file should know as well goes into a
  [note](../plugin/model.md#a-note-for-users-of-the-file).

If a question is still open, such as the sign of a flux, leave the output out of `recipes.yaml` until it is answered.
`run` writes it like any other, and a comment that says "check this first" doesn't stop that.

## A flux: `rsut`

`atmos.rsut.tavg-u-hxy-u.mon.glb` is the sunlight that goes back to space, in `W m-2`, and its table entry
says `positive: up`.

OpenIFS, the atmosphere model, has no such variable. It has the sunlight that comes in at the top
(`tisr`) and what stays after reflection (`tsr`), both counted downward. The difference is what goes out:

```yaml
tisr - tsr
```

`diagnose` isn't content yet:

```text
  units    failed
    [recipe] rsut: can't convert 'J m-2' to 'W m-2' (energy per area is not power per area: J m-2 is missing a time division)
```

These two are energies, summed over each model step. The model description knows how long a step is,
and `deaccumulate` divides by it:

```yaml title="recipes.yaml"
atmos.rsut.tavg-u-hxy-u.mon.glb: deaccumulate(tisr - tsr)
```

Now it is `ok`. But `deaccumulate(tsr - tisr)` would be `ok` as well, and every value would have the wrong
sign. For a flux, always compare `positive` with the direction the model counts in. The global mean
shows it at once: reflected sunlight, counted upward, can't be negative.

## One with a condition: `zos`

`ocean.zos.tavg-u-hxy-sea.mon.glb` is the sea surface height. FESOM, the ocean model, writes it as `ssh`, in
metres. That looks like the simplest case, so try `ssh`:

```text
  time     failed
    [recipe] ocean.zos.tavg-u-hxy-sea.mon.glb: the output is mon, its input comes more often; average it in the recipe: time_mean(ssh)
    ssh: stream fesom_2d_day is day
```

The files are daily. With `time_mean(ssh)` every stage is `ok`, and this is where it is easy to stop too
early. The description says:

> This is the effective dynamic sea level, so should have zero global area mean.

The global mean of `ssh` isn't zero, and no check says so. The recipe has to take it out:

```yaml title="recipes.yaml"
ocean.zos.tavg-u-hxy-sea.mon.glb: time_mean(ssh - global_mean(ssh, cell_area))
```

Read it from the inside: first the quantity CMIP means, then the average over the month. Most longer
recipes are built this way. For wind speed and humidity the order even
[changes the result](recipes.md#average-last).

## When nothing fits

Sometimes the science is clear, but arithmetic and the operations that come with mipwright can't express
it: an integral down to a certain depth, for example. Then it needs
[a new operation](../development/new-operation.md), a small Python function with a name and a test. Your
model's plugin can bring its own.

If you are tempted to put a correction for the model's files into the recipe, such as wrong units or a
missing value that means zero, put it in the [model description](../plugin/model.md) instead. There it is
fixed once, for every output that reads the variable.

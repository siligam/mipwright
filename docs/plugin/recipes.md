# 4. Recipes and reviews

`recipes.yaml` maps each CMIP7 output, by its branded name, to an expression over the model's
variables. A few for AWI-ESM3's output:

```yaml title="recipes.yaml"
atmos.tas.tavg-h2m-hxy-u.mon.glb: "`2t`"
atmos.rsut.tavg-u-hxy-u.mon.glb: deaccumulate(tisr - tsr)
ocnBgchem.fgco2.tavg-u-hxy-sea.mon.glb: scale(CO2f, factor=12.011, units="g mol-1")
ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb: PhyC + DiaC
ocean.areacello.ti-u-hxy-u.fx.glb: cell_area
seaIce.siconc.tavg-u-hxy-u.mon.glb: time_mean(a_ice)
```

A recipe holds the science and nothing else. Units, names, bounds and attributes follow from
the inputs and the CMIP7 tables. `rsut` names no units: `tisr - tsr` is in J m-2 per model step,
`deaccumulate` turns that into J m-2 s-1, and the run converts it to the table's W m-2.
`fgco2` multiplies by carbon's molar mass, and the factor carries its units, so the run can
convert mmol of carbon per m² and day into kg m-2 s-1. Backticks quote a name that doesn't
start with a letter, such as `2t`.

Each recipe reads its variables from one stream: the one it names (`` `NPPn@fesom_day` ``),
the variable's only stream, or the one at the output's frequency. The run never quietly
averages a finer stream behind the recipe's back. [Writing recipes](../using/recipes.md) has the
whole language, the operations and how the stream is chosen, and
[From an output to its recipe](../using/new-recipe.md) shows how to find the expression for an output.

## What the files can't tell

Some facts are in no file, so mipwright can't check them. The kit lists them, so that someone
who knows the model reads each line once. There are four such lists.

### Definitions

A recipe can pass every check and still make the wrong thing. REcoM has two kinds of phytoplankton. With
`NPPn` alone as the recipe of `intpp`, the units, the grid and the time mean are all right, and part of the
production is missing. `definition_review(model, recipes)` puts every recipe beside what CMIP says about the
output:

```
ocnBgchem.intpp
  tavg-u-hxy-sea.day.glb, tavg-u-hxy-sea.mon.glb
    CMIP    Primary Organic Carbon Production by All Types of Phytoplankton: Vertically
            integrated total primary (organic carbon) production by phytoplankton. This
            should equal the sum of intpdiat+intpphymisc, but those individual
            components may be unavailable in some models.
    recipe  NPPn + NPPd
```

There is one block for each variable. Outputs with the same description and the same recipe share an entry, so
AWI-ESM3's 596 outputs make 316 blocks. To give the list to someone who knows the model but not mipwright, write
it to a file:

```python
from pathlib import Path

import awiesm3
from mipwright.conformance import definition_review

blocks = definition_review(awiesm3.model(), awiesm3.recipes())
Path("definitions.txt").write_text("\n\n".join(blocks) + "\n")
```

If the model description has a [note](model.md#a-note-for-users-of-the-file) for an output, it is there too, between the two.

The question for them is whether each recipe means what CMIP says, word by word. mipwright can't answer it, and
doesn't record that somebody did. A recipe that doesn't compile is not on the list: `check_model` reports it.
For one output, [`mipwright explain`](../using/new-recipe.md#4-check-it) shows the same and more.

### Signs

A CMIP table fixes a direction for fluxes (`positive: up` for outgoing radiation). Models have
their own conventions. For other outputs only the standard name tells: `water_flux_into_sea_water` is positive into the
ocean, and a thickness is never negative. `sign_review(model, recipes)` lists both kinds, each output
with its recipe. Four of them for AWI-ESM3:

```
atmos.rtmt.tavg-u-hxy-u.mon.glb: positive down: rsdt - rsut - rlut
ocean.mlotst.tavg-u-hxy-sea.mon.glb: ocean_mixed_layer_thickness_defined_by_sigma_t: time_mean(-MLD4)
ocean.wfo.tavg-u-hxy-sea.mon.glb: water_flux_into_sea_water: scale(-fw, factor=1025, units="kg m-3") + scale(fw * ice_shelf_share, factor=25, units="kg m-3")
ocnBgchem.fgco2.tavg-u-hxy-sea.mon.glb: positive down: scale(CO2f, factor=12.011, units="g mol-1")
```

All four are right. The sunlight that comes in at the top of the atmosphere, less the sunlight and the
heat that go out, is what the planet gains, which is down. REcoM's `CO2f` is the flux into the ocean, which is down.
FESOM writes the mixed layer depth as a negative height, and its fresh water flux `fw` is positive out of the ocean, so both
need the minus.

To check a convention on real output, look at the global mean of a flux whose sign you know,
such as outgoing longwave at the top of the atmosphere. Then pin it in your test files by
giving each flux a value with the sign the model really writes.

### Scales

A file that says `1` says the value has no dimension. It doesn't say whether it is a fraction, a
percentage or grams per kilogram, so mipwright reads it as a plain fraction.
`factor_review(model, recipes, directory, year)` reads one year's file attributes and lists
every output with such an input. Without `units: "1"` on `a_ice`, AWI-ESM3's list would be:

```
seaIce.siconc.tavg-u-hxy-u.day.glb: a_ice: '1' names no scale; read as a plain fraction: a_ice
seaIce.siconc.tavg-u-hxy-u.mon.glb: a_ice: '1' names no scale; read as a plain fraction: time_mean(a_ice)
```

FESOM's `a_ice` really is a fraction (values from 0 to 1), so the description says
`units: "1"` and the list is empty. If a model writes percent under `1`, the description says
`units: "%"` instead.

### Sampling

`time_review(model, recipes, directory, year)` lists every output with an input whose time
method nobody states, neither the file nor the description. Such an input is read as a mean:

```
atmos.tas.tavg-h2m-hxy-u.mon.glb: 2t: neither the file nor the model description says how it was sampled; read as 'mean': `2t`
```

That line comes from a test file without XIOS's `online_operation`. AWI-ESM3's real files all
say it, so its list is empty. For a model whose files don't say, `time_method` on the stream
takes the output off the list.

Both lists also look at what a [derived input](../reference/model-description.md#derived) and the `level_terms` of a stream are made
from.

!!! success "The kit checks"
    `check_model` parses every recipe against the model's variables and compiles it against the
    CMIP7 tables, without reading a file. A misspelled variable or an unknown operation is
    found here. Whether the units convert needs the files' units, so `mipwright diagnose`
    checks that ([step 6](first-run.md)). `definition_review` and `sign_review` are for a person to read.
    `factor_review` and `time_review` should be empty, and the conformance test says so.

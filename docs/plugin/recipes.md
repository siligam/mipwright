# 4. Recipes and reviews

`recipes.yaml` maps each CMIP7 output, by its branded name, to an expression over the model's
variables. A few of AWI-ESM3's:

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
who knows the model reads each line once. There are three such lists.

### Signs

A CMIP table fixes a direction for fluxes (`positive: up` for outgoing radiation). Models have
their own conventions. `sign_review(model, recipes)` lists every output whose table fixes a
sign, with its recipe. For AWI-ESM3:

```
atmos.rsut.tavg-u-hxy-u.mon.glb: positive up: deaccumulate(tisr - tsr)
ocnBgchem.fgco2.tavg-u-hxy-sea.mon.glb: positive down: scale(CO2f, factor=12.011, units="g mol-1")
```

Both are right. OpenIFS counts radiation downward, so incoming minus net solar at the top is
what goes back out, which is up. REcoM's `CO2f` is the flux into the ocean, which is down.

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

!!! success "The kit checks"
    `check_model` parses every recipe against the model's variables and compiles it against the
    CMIP7 tables, without reading a file. A misspelled variable or an unknown operation is
    found here. Whether the units convert needs the files' units, so `mipwright diagnose`
    checks that ([step 6](first-run.md)). `sign_review` is for a person to read.
    `factor_review` and `time_review` should be empty, and the conformance test says so.

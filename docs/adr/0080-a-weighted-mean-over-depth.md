# 80. A weighted mean over the upper ocean

Status: accepted, 2026-12-30.

Context: CMIP7 asks for how much nitrogen and iron limit the growth of diatoms, as one value per column (`limndiat`, `limfediat`). The
table doesn't say how to get from the profile to one value. The OMIP protocol does: "the carbon biomass weighted average for the upper
100 m" (Orr et al., 2017, Table 11, footnote f). No operation can do that yet.

Decision: a new operation, `weighted_depth_mean(x, weight, thickness, depth=100)`: the mean of `x` from the surface down to `depth`
metres. Each layer counts by `weight` times `thickness`.

```yaml
ocnBgchem.limndiat.tavg-u-hxy-sea.mon.glb: weighted_depth_mean(limNd, DiaC, hnode, depth=100)
```

- **The thickness is an input of its own.** It has to be a length, so a recipe that forgets it is refused.
- **The depth has to be an edge between two layers.** Otherwise it is refused. No layer is cut in two until a model needs it.
- **A column that ends above the depth** gets the mean of the water it has.
- **A weight below 0 counts as 0.** Transport in a model can make a concentration slightly negative. As a weight it could give a mean
  outside the range of `x`.
- **No weight above 0 in the column.** The result is missing.
- **A layer where only some of the three are missing.** The result is missing. The layer is not left out silently. Where all three are
  missing, or the thickness is 0, there is no water.
- **The layers' bounds** have to be on the data, and begin at the surface. The run passes them to the operation, as it passes the
  periods to `time_mean`.
- **It isn't linear** (ADR 30), so a run warns when its inputs are means over more than an hour.

Units are those of `x`.

`weighted_time_mean` (ADR 74) is stricter: there a weight below 0 gives a missing result. Its weight is a fraction of the area, where a
negative value is an error. Here it is a concentration, where small negative values are normal.

Rejected:

- `weight=DiaC * hnode` as one input. A recipe without `hnode` would run and give a wrong mean.
- Missing where a weight is below 0. It would leave holes in the map because of traces of carbon.
- All weights as they are. The mean can then be below 0 or above 1.
- The upper 100 m without the weight. It is another quantity, and the protocol asks for the weight.
- A general `depth_mean` with the weight left out. No output needs it yet.

Consequences: both outputs become possible. Their note (ADR 77) says how the mean is made, and that it is made from monthly means: the
exact value would weight each time step, but the model writes the limitation once a month. These are
the first of AWI-ESM3's recipes that ADR 30 warns about.

# The overturning, with small numbers

In the Atlantic, warm water goes north near the surface, gets cold, sinks, and comes back south at depth. The
overturning (`msftm`) says how much. CMIP7 also asks for it sorted by density in place of depth, and then no
single file of a model has the whole answer. This page does the calculation with numbers you can add up in your head.

The recipe for AWI-ESM3 is short, but [what it is made from](../explore.md?output=ocean.msftm.tavg-rho-hyb-sea.mon.glb) is not:

```yaml
ocean.msftm.tavg-rho-hyb-sea.mon.glb: scale(overturning_by_density(std_dens_DIV + std_dens_DIVbolus, strait_flow), factor=1030, units="kg m-3")
```

## What the model knows

Water has to be sorted by its density in every time step, while the model runs. Monthly means can't be sorted afterwards.
FESOM does this, and writes how much water of each density flows into each cell. Here are three classes of density in an
ocean basin that is open in the north, with four bands of latitude in place of the many cells:

<div class="mw-overturning" markdown>

| Density | 0 to 20° N | 20 to 40° N | 40 to 60° N | north of 60° N | through the strait |
|---|--:|--:|--:|--:|--:|
| Light | −1 | 3 | 9 | 4 | 1 |
| Middle | 0 | −2 | 0 | 4 | 0 |
| Dense | 1 | −1 | −9 | −8 | 0 |

Plus is water that flows into the band, minus is water that leaves it. Between 40 and 60° N, 9 come in as light water, get cold,
and leave as dense water. Each band adds up to 0, because the ocean doesn't fill up.

The last column is what comes in through a strait in the far north, like the Bering Strait. It is already part of what flows
into the northernmost band.

## The calculation

Nobody has to know the velocity at a latitude. What flows into all the water north of it must have crossed the latitude, or come
through the strait. So for each latitude:

1. **Add up** all bands north of it, for each density.
2. **Take away** what came through the strait. What is left crossed the latitude: plus went north, minus went south.
3. **Sum from the dense end**: each class counts together with all denser ones, times −1. The minus is from the definition: north
   near the surface and back south at depth gives a positive number.

<div class="mw-overturning-try" hidden></div>

The result for all four latitudes:

| Density | 0° | 20° N | 40° N | 60° N |
|---|--:|--:|--:|--:|
| Light | 1 | 1 | 1 | 1 |
| Middle | 15 | 16 | 13 | 4 |
| Dense | 17 | 18 | 17 | 8 |

</div>

**The largest number in a column** is the strength of the overturning at that latitude: 18 at 20° N.

**The light row isn't 0.** It is everything together, and the water from the strait also has to leave to the south. If you forget
the strait, only this row changes here, because all that comes through is light. It becomes 0, as if the basin were closed.

## How sure each part is

- **The total through the strait is exact.** It is the model's own flow along the edge between the basins.
- **Its split between the densities is approximate.** FESOM has no density classes for a flow through a line. So
  `through_openings` takes the whole column of water to move at one speed. The strait is shallow, so the error is small.
- **That all of a class counts at its own value is a judgement.** FESOM's files don't say how much of a class is denser than its
  value. We sorted one flow in two ways to choose.

More: [`overturning_by_density`](../reference/recipes.md#overturning_by_densityinflow-openings) and
[`through_openings`](../reference/recipes.md#through_openingseastward-northward-thickness) in the reference,
[ADR 0087](../adr/0087-the-overturning.md) for the sign and the overturning on depth,
[ADR 0090](../adr/0090-the-overturning-by-density.md) for the one by density.

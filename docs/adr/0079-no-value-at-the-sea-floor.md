# 79. No value at the sea floor

Status: accepted, 2026-12-29.

Context: REcoM gives the sinking fluxes at the edges of the layers. At the sea floor it writes 0, on purpose: what arrives there is in
other variables. The 0 looks like a value. `layer_mean` would halve the deepest layer with it, and `at_depth` would pull a value
towards 0 or return the 0 itself.

Decision: the model description can say so for a variable whose values are at the edges.

```yaml
expC:
  streams: [fesom_mon]
  level_kind: depth
  missing_at_floor:
    reason: REcoM writes 0 there; what reaches the floor is in bflxC (recom_sinking.F90)
```

- After reading, the run sets the deepest value of each column to missing. `layer_mean` and `at_depth` then give missing where they
  would need it, by the rules they already have.
- The deepest value is the last one in the column that isn't missing. It isn't found by looking for zeros, because a 0 at the surface
  or under an ice shelf is real: nothing sinks in from above.
- It needs a file where everything below the floor is missing already. The person who describes the model has to check that.
- It is refused for values in the layers, whose deepest value is a real one, and together with `missing_means`, which would fill
  the floor in again.
- The reason goes into the run record. The outputs get a note (ADR 0077) that says where values are missing and why.

Rejected:

- An operation in each recipe. It is a fact about the variable, so it is written once (ADR 0020), and no recipe can forget it.
- The flux at the upper edge alone for the deepest layer. In shallow water it is far too low.
- The flux into the sediment as the lower edge. It is the sum for all floors of a column, not only for the deepest.
- Working out the flux at the floor from concentrations and sinking speeds. Possible, but it repeats a part of the model for one layer.

Consequences: the deepest layer of `expc` and `expcalc` has no value, so a sum over all layers leaves it out.

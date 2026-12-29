# 76. A masked field and its weight in one mean

Status: accepted, 2026-12-29. Extends ADRs 73, 74 and 75.

Context: CMIP7 asks for the monthly temperature of the snow on land (`tsn`), as a mean over time weighted by the mass of the snow. As
a recipe this is `weighted_time_mean(tsns, <mass of the snow>)` on daily means. Two rules are in the way:

- A mask that changes is read at the output's frequency (ADR 73). For a monthly output made from days that is the month's
  snow, which doesn't have the time steps of the daily temperature, so the output is refused.
- An input whose mask changes, without a value outside, is refused with every operation over time (ADR 75), because one missing day makes the
  month missing. A temperature has no right value outside. But in `weighted_time_mean` a day of weight 0 doesn't count,
  whether the field has a value or not (ADR 74).

Decision:

1. **A mask that changes is read at the frequency of the input it is for.** Daily temperatures get the day's snow, whatever the output
   is. For all outputs so far this is the same as before. A stream named in the mask (`snw@oifs_day`) still wins. A mask that stays
   the same goes by the output's frequency as before: any of its streams would do.
2. **`weighted_time_mean` takes a field that is missing outside a mask that changes, if its weight is 0 outside the same mask.** Field and
   weight then agree on each day: both have a value, or the day doesn't count.

```yaml
variables:
  tsns: {streams: [oifs_day_snow], mask: snow}  # as today
  snw_weight:  # the water in the snow, as a weight
    streams: [oifs_day]
    variable: snw
    mask: snow
    outside:
      value: 0
      reason: up to the limit of the mask it counts as no snow, and there is none on the sea
```

The recipe is then `landIce.tsn.tavg-u-hxy-lnd.mon.glb: weighted_time_mean(tsns, snw_weight)`.

- **Checked before any data is read.** The weight has to be one variable, not an expression, with the same mask and
  `outside: {value: 0}`. Otherwise the refusal says what is missing. The field may be an expression.
- **Everywhere else as before.** The same field in `time_mean`, or a second time outside the weighted mean, is refused.
- **No snow in the whole month.** The weights add up to 0, so the output is missing, as CMIP7 asks.
- **A value missing inside the mask** makes its month missing, as in ADR 74.
- **How the core knows.** `Operation` gets a field, `weighted`, that says that its second argument is a weight. No operation is named in the check.

Rejected:

- The month's snow as the mask for daily values. A month with one day of thin snow can be below the limit and would be lost, and in the
  others days without snow would count with the filler that the model writes there.
- No mask on the temperature, only the weight. Small rests of snow have a weight too, and in a month with little snow the
  filler gets into the mean.
- Allowing any weight. With plain `snw`, a day with a tiny rest of snow has a weight and no temperature, so the whole month would be
  missing without a message.
- A second mask, `snow_day: {variable: snw@oifs_day, ...}`, instead of rule 1. It works, but the limit is then in two places.
- `outside` for the temperature. No number is right there.

Consequences: monthly `tsn` over land becomes possible for AWI-ESM3. Daily `tsn` doesn't: the weighting within a day would need
steps shorter than a day. `time_change` still refuses every mask that changes.

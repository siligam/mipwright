# 75. What a value is outside a mask that changes

Status: accepted, 2026-12-29. Extends ADR 73.

Context: CMIP7 asks for the monthly thickness of the snow on sea ice (`snd`, `area: time: mean where snow`). The data request
says how to get it: the total volume of the snow divided by the area of the snow. FESOM writes the volume (`m_snow`), but not
the area. It spreads the snow over all the ice of a cell, so the area with snow is the ice fraction `a_ice` on a day with
snow, and 0 on a day with bare ice.

As a recipe this is `time_mean(m_snow) / time_mean(a_ice where there is snow)`. A mask can cut `a_ice` to the days with snow, but it
leaves the other days missing, and one missing day makes the month missing. So a mask that changes is refused with `time_mean`
(ADR 73). For an area, missing is also the wrong answer: where there is no snow, its area is known. It is 0.

Decision: a variable with a mask that changes may say what its value is outside.

```yaml
variables:
  a_snow:  # area of the snow on the ice, as a fraction of the cell
    streams: [fesom_ice_day]
    variable: a_ice
    units: "1"
    mask: snow_on_ice  # m_snow > 0, changes: true
    outside:
      value: 0
      reason: FESOM spreads the snow over all the ice of a cell, so its area is that of the ice, or 0 without snow
```

The recipe is then `seaIce.snd.tavg-u-hxy-sn.mon.glb: time_mean(m_snow) / time_mean(a_snow)`.

- **Like `missing_means`.** A value and a reason, both needed (ADR 16). The run record and `diagnose` show them.
- **Order.** `missing_means`, then the mask with `outside`, then the recipe. The mask is applied at each time step of the input,
  before any mean.
- **Outside only.** A cell that is inside and has no value stays missing, and so does its month.
- **Means over time.** `time_mean`, `weighted_time_mean`, `time_max` and `time_min` accept such a variable. A variable whose
  changing mask has no `outside` is refused with them, as before. `time_change` still refuses both, until an output needs it.
- **Refused when the description is loaded:** `outside` without a `mask`, or with one that doesn't change. No output needs that,
  and a 0 over the sea is what ADR 60 removes.
- **The same field twice.** `a_ice` and `a_snow` are one field in the files. Two variables of a stream can't have the same
  name there, because nothing would tell them apart. One with `outside` is exempt: it is made from the field. A recipe
  still can't use both, because a reader finds a field by its name in the files (ADR 19).
- **No snow in the whole month.** 0/0, so the output is missing, as `sithick` is without ice.

Rejected:

- `where(a_ice, m_snow > 0)` in the recipe. How FESOM spreads its snow is a fact about the model (ADR 60 and 73 say the same).
- `weighted_time_mean(h_snow, a_snow)`. FESOM divides by at least 0.001 of ice, so `h_snow` is too thin where there is
  less, and the volume would not come out right. It would also need `h_snow`, whose mask changes, in a mean.
- `time_mean(m_snow) / time_mean(a_ice)`. Bare ice would count as snow of 0 m, which makes the snow too thin in the months
  when it melts.
- 0 outside every mask that changes. For a temperature that would be wrong without any message.

Consequences:

- Monthly `snd` over sea ice becomes possible for AWI-ESM3.
- A day on which the snow melts away counts with its whole ice area, by the rule of ADR 73: a cell is inside for a whole step
  or not at all. The thickness of such a month comes out slightly too small. Daily files can't show how much.
- `tsn` over land needs more. Its weight, the mass of the snow, could use `outside`. But the temperature has a changing mask too, without a
  value outside, and the mask is read at the output's frequency: monthly snow for daily temperatures.

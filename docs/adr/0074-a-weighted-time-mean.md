# 74. A mean weighted by something that comes and goes

Status: accepted, 2026-12-29. Extends ADR 17.

Context: CMIP7 asks for the monthly velocity and surface temperature of the sea ice (`siu`, `siv`, `ts`) as
`area: time: mean where sea_ice`. The data request's processing note for them says how: multiply each time step that has ice by
the ice's area fraction, add them up, and divide by the sum of the fractions (Notz et al., 2016, appendix C). A day with
little ice then counts little.

As a recipe this is `time_mean(uice * a_ice) / time_mean(a_ice)`. But a model may write no velocity where there is no ice, as
FESOM does. The product is missing on such a day, and with it the whole month. Saying in the model description that a missing
velocity means 0 would repair the mean and break the daily output, which has to stay missing there.

Decision: `weighted_time_mean(x, weight)` is a recipe operation. Each step counts by its length times `weight`.

- **Weight 0.** The step doesn't count, whether `x` has a value there or not.
- **No weight in the whole period.** The result is missing.
- **`x` missing where the weight is above 0.** The result is missing, as with `time_mean`. The step is not left out silently.
- **A weight that is missing or below 0.** The result is missing. If a missing weight means 0, the model description says so
  (`missing_means`, ADR 16).
- **Time.** Periods, bounds and refusals are those of `time_mean`.
- **A single step in a period is refused.** The weight would cancel out and leave the plain mean. This happens easily: if a
  variable has a monthly stream too, a monthly output reads that one unless the recipe names another.

Units are those of `x`. The output's `cell_methods` come from the table as before.

Rejected:

- `time_mean(x, weight=a_ice)`. A keyword in a recipe is a number or a text. An input there would change the recipe language for
  one operation.
- An operation `fill(x, 0)`. It would let a recipe turn any missing value into a number, with no reason given.
- Leaving out missing steps in `time_mean`. A gap in the data would look like a day without ice.
- A warning when the table says `area: time: mean where ...` and the recipe has no weight. Maybe later: a recipe can also do it
  as a quotient of two means, such as volume by fraction for the thickness, and that is right.

Consequences: monthly `siu`, `siv` and `ts` over sea ice become possible. A mask that changes in time still doesn't go with an
operation over time (ADR 73), so the temperature of the snow on land, weighted by its mass, needs more than this.

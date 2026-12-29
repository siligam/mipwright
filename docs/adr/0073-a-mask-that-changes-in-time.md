# 73. A mask that changes in time

Status: accepted, 2026-12-29

Context: CMIP7 asks for some quantities only where there is snow, such as the daily temperature of the snow on land (`ts`,
`time: mean where snow (on land)`), and wants the monthly sublimation (`sbl`) missing where land has no snow. Snow comes and
goes, so the cells differ from day to day. A mask has to be the same at all time steps so far (ADR 60). Without one, the file
has a number where there is no snow: some models write the melting point there, which looks like a real temperature.

Decision: a mask may change in time if the model description says so.

```yaml
grids:
  oifs_native:
    masks:
      land: {variable: slt, above: 0}
      snow: {variable: snw, above: 0.001, changes: true}  # kg m-2
variables:
  snw: {streams: [oifs_mon_land, oifs_day], mask: land}
  tsns: {streams: [oifs_day_snow], mask: snow}
```

- **Said, not guessed.** Without `changes: true`, a mask that differs between time steps is refused as before. A land mask
  that changes is a mistake in the files.
- **Which steps.** The mask's variable is read at the output's frequency: the day's snow for a daily output, the month's for a
  monthly one. Its time steps have to be those of the data, or the output is refused. No step is filled in from another one.
- **What inside means.** A cell is inside for a whole step or not at all, by the mean of that step. A day on which the snow melts
  at noon counts as a day with snow, and its value is not changed.
- **The limit is the model's.** Models keep tiny rests of snow that mean nothing. The description gives the limit, in the
  units of the mask's variable, and the run record has it.
- **A mask on a mask.** The variable of a changing mask may have a fixed mask itself. `snw` is only for land, so `snow` is
  snow on land, and the sea is outside. No longer chain.
- **None inside.** One time step without any cell inside is fine: there may be no snow. That isn't looked at before the output is
  written, because it would mean reading the whole variable once more. The checks of ADR 69 find it in the file: one without
  any value is refused, and `run` warns of time steps without one.
- **The run record** has the rule, and that it was applied at each time step.

Rejected:

- An operation in the recipe, `where(tsns, snw > 0.001)`. That the file has a filler where there is no snow is a fact about the
  model's file (ADR 60), and each recipe would repeat the limit.
- Taking the filler itself for missing. Melting snow has exactly that temperature too.
- One mask for the whole run, of the cells that ever have snow. Most of its values would be fillers.

Consequences: `ts` and monthly `sbl` over land for AWI-ESM3. The mask is worked out lazily, step by step, since a year of it
is as large as the data. Not possible yet: a changing mask together with `time_mean` or `time_change` in one recipe, and
weighting the time mean by the snow, which `tsn` asks for. Outputs `where sea_ice` could use the same with the ice
concentration.

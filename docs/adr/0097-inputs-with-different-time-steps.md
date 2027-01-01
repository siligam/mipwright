# 97. Inputs with different time steps in one recipe

Status: accepted, 2027-01-01.

Context: everything a recipe reads is one dataset with one time axis. Inputs with other time steps are refused, because numbers of
different times can't be added. But some outputs need two inputs that the model writes at different steps. AWI-ESM3 has the precipitation
every hour and the snowfall every 3 hours, and the rain is the difference. Its ozone on pressure levels is monthly, and the surface
pressure that says what is below the ground is hourly on that grid. As means over the same days or months they do fit together.

Decision: a recipe can have inputs with different time steps if each is inside an operation over time of its own.

```yaml
atmos.prra.tavg-u-hxy-u.mon.glb: time_mean(pr) - time_mean(prsn)
```

- **Nothing new to write.** That every input has to be inside an operation over time was the rule already, once one of them is
  ([ADR 17](0017-time-mean-in-recipes.md)). What changes is that two such operations can have inputs with different steps.
- **Each operation is done by itself.** What it needs is read, compared with the run's years, cut and checked on its own time axis, with the
  same stages as an output. So a gap, a missing year or a wrong time method is found in the input that has it.
- **The results have the output's time steps.** Their stamps and bounds are compared, and their cells and levels. Then the rest of the recipe
  goes on with them.
- **Inside one operation, all inputs still have the same steps.** `time_mean(pr - prsn)` is refused, and the message says what to write.
- **Only recipes that need it take this way.** If all inputs have the same frequency, everything is done as before, in one go.
- **The run record** has one entry for each operation, under its text: how many input steps it had, and from when to when. `diagnose` shows
  what was read for each.

Rejected:

- Putting the coarse input on the fine steps, by repeating or interpolating it. That makes numbers that the model never wrote, and for
  anything that is not linear the result depends on how it was done.
- Derived inputs with operations over time ([ADR 89](0089-an-input-made-by-a-recipe.md)). The output's recipe would no longer show how time
  is treated, and the check against `cell_methods` would have to look in two places.
- Several time axes in one dataset. Every stage, operation and reader could then get the wrong one.

Consequences:

- The mean of a product of two such inputs is not possible, and shouldn't be: the model didn't write what it needs.
- `time_change` can't be combined with this, and the formula of the levels and masks can't use it.
- `Workbench` can't read such an output yet, as with masks and derived inputs.
- AWI-ESM3 gets 4 more outputs: rain, monthly, every 6 hours and daily over land, and ozone on pressure levels.

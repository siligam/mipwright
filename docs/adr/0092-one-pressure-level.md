# 92. One pressure level

Status: accepted, 2026-12-31

Context: CMIP7 asks for some fields at a single pressure, such as the daily temperature at 700 hPa and the daily vertical velocity at
500 hPa. In the file, the pressure is one number and not a dimension. AWI-ESM3 writes these fields on 19 levels, with 700 and 500 hPa
among them, but a recipe had no way to take one. The kind for pressure levels (`plev19`) picks its levels by itself, because the output has
them all as an axis.

Decision: a new operation, `at_pressure(x, pressure=70000)`, with the pressure in Pa, as in CMIP7's tables.

- **The level has to be there.** It is taken as it is. A pressure without a level is refused, and the message lists the levels there are.
- **The pressure has to fit the output.** A recipe with another pressure than the output's is refused before data is read, as for a depth
  (ADR 78). That also finds a pressure in hPa.
- **What is below the ground is another step**, `above_surface` (ADR 25). Some of these outputs want values only where there is air, others
  everywhere, and the recipe shows which.

Rejected:

- Interpolating, as `at_depth` does. Between pressure levels it is an open choice: linear in pressure or in its logarithm, and for the
  height something else again. The levels CMIP7 asks for are usual ones that a model can write. If one can't, that is a new decision.
- Letting the axis kind pick the level. It would save a few words in the recipe, but the kind for single values would then have to
  know about pressure, and a field that has the wrong levels by mistake would get through.

Consequences: 2 more outputs for AWI-ESM3. The others at one pressure that it could fill (temperature at 850 hPa, height at 10, 500 and
1000 hPa) need one line each.

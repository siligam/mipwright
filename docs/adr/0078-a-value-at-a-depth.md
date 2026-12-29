# 78. A value at a depth

Status: accepted, 2026-12-29.

Context: CMIP7 asks for some ocean fields at one depth: the sinking fluxes at 100 m and 1000 m (`expc`, `expcalc`, `epn`, `epsi`), and
six daily fields at 20 bar, about 200 m (`o2`, `ph`, `chl`...). A model may have a level at exactly that depth, or one above and one below it.
So far mipwright refuses to interpolate.

Decision: a new operation, `at_depth(x, depth=100)`, with the depth in metres.

- **A level at that depth is taken as it is.** Otherwise the value is linear in depth between the level above and the level below.
- **Missing if a level it needs is missing.** Nothing is guessed below the sea floor.
- **A depth outside the levels is refused.** No extrapolation.
- **It works in the layers and at their edges** (`level_at: edges`), because it only needs the depth of each value.
- **The depth has to fit the output.** For an axis in metres (`depth100m`), a recipe with another depth is refused before data is read.
  `op20bar` is a pressure (20.2 bar), so mipwright can't compare; the recipe says `depth=200`.

mipwright still doesn't interpolate on its own. Here it is in the recipe, where the person who knows the model writes it and everyone can
see it, as with `layer_mean` (ADR 0062). Pressure levels stay as they are: picked from the data, or refused.

Rejected:

- The nearest level. At 1000 m, FESOM's nearest edge is 40 m away, and the file would still say 1000 m.
- Letting the axis kind do it by itself. That hides a choice outside the recipe (ADRs 0004 and 0018).
- Taking the depth from the output, without `depth=`. It doesn't work for `op20bar`, and the recipe wouldn't show what happens.

Consequences: "Interpolation" on the Status page needs new words. A mean down to a depth (`thetao` in the upper 300 m) is another
operation, not this one.

# 71. A mass fraction is not taken for a mole fraction

Status: accepted, 2026-12-28

Context: OpenIFS writes CO2 and ozone in `kg*kg-1`, CMIP7 asks for `co2` in `mol mol-1` or `1E-06`. Both cancel to a plain
number, so the conversion had the factor 1, and CO2 would have come out 1.5 times too high. Dimensions can't show this.
The units as they are written do, and so does the CF standard name (`mole_fraction_of_...`).

Decision: the units stage compares what the inputs' units say with what CMIP asks for, before anything cancels. A mass
fraction where a mole fraction is wanted, or the other way round, is refused if the recipe never multiplies or divides.
Any factor in the recipe is enough: `co2 * 28.9644 / 44.0095`.

Rejected:

- Converting by itself. It would need to know which gas a variable is, and whether the air is dry or moist.
- Checking the factor's value, or asking for its units. The recipe is where a person decides this, and a plain number is
  the shortest way to write it.
- A warning. The values are wrong, so this is not the case of [ADR 70](0070-unusual-but-right-gets-a-warning.md).

Consequences: a recipe with a wrong factor passes, and so does one with a factor for something else. If the file or the
model description says `1`, nothing says which fraction it is, and the output is written. So for such a variable the
model description should say `kg kg-1` and not `1`. Volumes (`m3 m-3`) are not looked at.

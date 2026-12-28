# Units

A wrong factor is the hardest mistake to see in a CMIP file. The field looks right, only
a thousand times too large. So in mipwright nobody converts units by hand. Units come in with the
data, travel through the recipe, and are converted once, at the end.

[Writing recipes](../using/recipes.md#units-flow-up) shows how they travel. This page is about
where they come from.

## Four sources, and one refusal

<figure class="mw-figure">
--8<-- "i14-units-sources.svg"
<figcaption>The file's units count, unless the model description gives a reason. When the two
contradict each other, a person has to decide.</figcaption>
</figure>

**The file** is the first source. The model description can **declare** units, but only for a
file that has none. It can't quietly replace what a file says:

```text
[model] 2t: file says 'degC', model description says 'K'; write a correction (with its reason) if the file is wrong
```

**A correction** is for a file that is wrong. It says what the file says, what is true and why.
REcoM writes dissolved iron as `[mmol/m3]`, and the values are µmol. Once the model is fixed, the
correction would do harm, so it stops working by itself:

```text
[model] DFe: correction expects the file to say '[mmol/m3]', it says 'umol m-3'; check the correction is still needed
```

## When `1` is not enough

Units of `1` say that a value has no dimension. They don't say whether 0.5 means half or half a
percent. Read as a fraction, converting to CMIP's `%` multiplies by 100. If the model already
wrote percent, that is a hundred times too much, and no unit check can see it.

mipwright doesn't refuse here, because most files that say `1` do mean a plain fraction. It
goes on, and says what it assumed in the diagnose report and the run record:

```text
a_ice: '1' names no scale; read as a plain fraction
```

A line in the model description (`units: "1"` or `units: "%"`) settles it for every output.

## Two fractions that look the same

`kg kg-1` and `mol mol-1` are both plain numbers once the units cancel, but for CO2 in air one is 1.5 times the other. So
mipwright looks at how the units are written, and refuses one where CMIP asks for the other unless the recipe has a
factor ([When you need a factor](../using/recipes.md#when-you-need-a-factor)). If a file says `1`, nothing shows which it
is. Say it in the model description: `units: kg kg-1`.

## Checked before computing

Only units are needed to know whether a recipe can work, so this is checked before any value is
read. An energy where a power is wanted stops there
([units refusals](../using/refusals.md#units)). What units can't see is a wrong sign or a missing
term. For those, there are the [review lists](../plugin/recipes.md#what-the-files-cant-tell).

More: [ADR 0006](../adr/0006-units.md), [ADR 0014](../adr/0014-dimensionless-scales.md),
[ADR 0071](../adr/0071-mass-and-mole-fractions.md).

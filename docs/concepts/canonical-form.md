# The canonical form

Every model has its own habits. Time is `time_counter` in one and `time` in another. Cells are
`nod2`, `ncells` or a plain `lat` and `lon`. If the rest of mipwright had to know these names,
each new model would add another branch to every step.

Instead, there is one place where a model's habits end: the reader. It returns the data in the
**canonical form**, one layout in memory that is the same for every model.

<figure class="mw-figure">
--8<-- "i6-canonical-form.svg"
<figcaption>AWI-ESM3's files on the left, the canonical form on the right. Names go by role: what
a dimension is for, not what the model calls it.</figcaption>
</figure>

## Not CMIP's form

The canonical form looks a bit like a CMIP file, but it isn't one. The variable is still called
`2t`, in the model's units, and depth is `level`, not `lev`. CMIP's names come later, from the
spec. In between, recipes work on data that is neither tied to a model's file layout nor to
CMIP's.

What it adds is what a file often leaves unsaid. Each data variable has units. Levels say what
they are (`pressure`, `depth`, `height`, `model`) and which way is up. A field summed over each
model step says over how long. A field with a known time method carries it.

## Checked at the door

Each dataset a reader returns is checked, and everything wrong with it is listed at once.
A reader that forgot to rename the time axis and to pass the units on would get:

```text
[canonical] the xios reader returned a dataset that isn't canonical
  - dimension 'time_counter' is not canonical (known: bound, category, cell, lat, level, lon, time, vertex)
  - 2t: no units
  - 2t: dimensions time_counter are not canonical
```

The check looks at names, attributes and coordinates, never at the data's values, so it costs
almost nothing on large files.

## What it means for you

If you write recipes, you never see it: use the model's variable names and forget the
files. If you add a model, it is your target, and [The reader](../plugin/reader.md) shows how to
get there. The [reference](../reference/canonical-form.md) has the full definition.

More: [ADR 0002](../adr/0002-canonical-form.md).

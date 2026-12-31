# A new axis kind

An output is refused with "no kind takes it": the CMIP7 tables ask for an axis mipwright doesn't
know yet. An axis kind is one module that knows how to finish one kind of axis and how to check
it. This page walks through `pressure`, in `src/mipwright/kinds/pressure.py`.

[Axis kinds and finishing](../concepts/axis-kinds.md) explains the idea, and
[Status](../status.md) lists the axes no kind takes.

## 1. Claim the axis

Every axis in the tables has an entry. A kind looks at the entry and says whether it is its own:

```python
class Pressure:
    name = "pressure"
    canonical_dims = (canonical.LEVEL,)

    def claims(self, name, entry):
        return (
            entry.get("axis") == "Z"
            and entry.get("standard_name") == "air_pressure"
            and not entry.get("value")
        )
```

`canonical_dims` says which canonical dimensions the kind turns into output. The last line of
`claims` leaves an axis with one fixed value, like the pressure level `p850`, to the kind
`scalar`.

Claim by what the entry says, not by a list of names, so the next table release works too. No
axis may be claimed twice. `test_no_table_axis_is_claimed_twice` checks that for every axis in the
tables.

Horizontal kinds are the exception. They claim nothing, because the model's grid chooses them.

## 2. Finish it

`finish(ds, spec, axis)` gets canonical data and returns it with this axis as the tables want it.
For `pressure`:

1. Refuse data without levels, or with levels of another kind.
2. Convert the levels to the table's units.
3. Find each requested level in the data. List all that are missing, and refuse.
4. Rename `level` to the table's name, and write the requested values and attributes.

`coordinate_attrs(axis)` from `mipwright.kinds` gives the attributes. The rules:

- Select, rename and sort, but don't compute with the data. It stays lazy.
- Take everything about the output from `spec` and `axis`. Don't write CMIP names into the module.
- Don't invent. `pressure` never interpolates, and `depth` refuses layers without bounds.
- Use up the support variables you are responsible for, such as `level_bounds`: rename them or
  drop them. Finishing refuses any that are left over.

## 3. Check it

`checks()` returns what must hold afterwards:

```python
CHECKS = (
    Check("pressure.attrs", _attrs, "pressure coordinate attributes"),
    Check("pressure.values", _values, "exactly the requested levels, in order"),
)
```

Checks run on the finished data, and again on the file after it is written. They read the
coordinate and its bounds, never the data. `attrs_problems` and `bounds_problems` from
`mipwright.kinds` do the usual part.

You don't need a check for the data type. Finishing compares every coordinate and its bounds with the type in the
table (`coordinates.type`), whichever kind made them. For numbers that is nearly always `double`, so write float64.
`as_float64` turns a float32 0.45 into 0.45, not 0.44999998807907104. Use it before you convert units.

A check isn't there to repeat `finish`. Ask what a file would look like if `finish` were wrong.

## 4. Register it

```toml title="pyproject.toml"
[project.entry-points."mipwright.kinds"]
pressure = "mipwright.kinds.pressure:KIND"
```

`KIND` is an instance: `KIND = Pressure()`. A plugin can register a kind too.

## 5. Test it

`tests/test_kinds.py` has these for each kind:

- an output that needs the axis compiles, and its finished data passes every check
- each refusal, with its message
- each check, on data that was broken on purpose
- the checks with the `no_reads` fixture

Then write one file and run the official checker on it.

## If the canonical form is too small

Some axes need something readers can't express yet. Hybrid model levels, for example, came with
coefficients that had no place in it ([ADR 0056](../adr/0056-levels-with-a-formula.md)). Then the canonical form grows first: a new entry in `canonical.py`, a check for it
there and in the conformance kit, a row on its [reference page](../reference/canonical-form.md),
and a [decision record](index.md#when-to-write-a-decision-record).

That has happened before. The first native grid needed small edits to three modules
([ADR 0009](../adr/0009-support-variables-and-coordinates.md)). The test for a good edit is that it
replaces a special case with a rule.

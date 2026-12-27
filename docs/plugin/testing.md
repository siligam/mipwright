# 5. Test files and the conformance kit

Real model output is big, and it lives on one machine. The conformance kit lets you check a
plugin anywhere, in seconds, on files you make yourself. This is the fast half of the
[loop](index.md#how-it-goes).

## Files laid out like the model's

Write a small helper that produces files laid out like the model's: the same names, dimensions,
attributes, time convention and units, wrong units included, on a tiny grid. Base it on real
headers (`ncdump -h`), and note where and when you read them. AWI-ESM3's helper,
`examples/awiesm3/tests/xios_files.py`, starts like this:

```python
"""XIOS-like files for tests, laid out like AWI-ESM3's esm-hist OpenIFS output (headers read on
Levante, 2026-12-20): names, dimensions, time_centered, XIOS attributes, positive "up" levels."""
```

It writes a 4 × 8 grid in place of the real 192 × 400, and FESOM files on a mesh of six nodes,
with the mesh files to go with them. Everything the reader cares about is there: the time
bounds, `time_centered`, `online_operation`, `positive: up` on pressure levels, and REcoM's
bracketed units.

## The conformance test

The test is the same for every model. This is AWI-ESM3's, shortened. The whole of it is
[`test_conformance.py`](https://github.com/siligam/mipwright/blob/main/examples/awiesm3/tests/test_conformance.py):

```python
from mipwright.conformance import (
    check_model,
    check_reader,
    definition_review,
    factor_review,
    failures,
    sign_review,
    time_review,
)

MODEL = awiesm3.model()
YEARS = (1850, 1851)


def test_model_and_recipes_conform():
    assert failures(check_model(MODEL, awiesm3.recipes())) == []


def test_reader_conforms_for_every_variable(tmp_path):
    for year in YEARS:
        ...  # write every variable's files for the year, as the model does
    mesh = mesh_diag(tmp_path / "core3")
    model = replace(
        MODEL, grids={**MODEL.grids, "core3": replace(MODEL.grids["core3"], path=str(mesh))}
    )
    assert failures(check_reader(model, tmp_path, YEARS)) == []
    assert factor_review(model, awiesm3.recipes(), tmp_path, YEARS[0]) == []
    assert time_review(model, awiesm3.recipes(), tmp_path, YEARS[0]) == []


def test_definitions_to_review():
    review = definition_review(MODEL, awiesm3.recipes())
    (intpp,) = (block for block in review if block.startswith("ocnBgchem.intpp\n"))
    assert "recipe  NPPn + NPPd" in intpp


def test_signs_to_review():
    review = sign_review(MODEL, awiesm3.recipes())
    assert any(line.startswith("atmos.rsut.") for line in review)
```

Use two years, so the test crosses a year boundary. The model
description doesn't say where the mesh is, so the test sets the grid's `path` to its own small mesh
with `dataclasses.replace`.

`failures` turns the results into one line per problem, so a failing assertion shows
everything that is wrong at once. When nothing is, every check passes:

```
files_found pass    read pass    canonical pass    lazy pass    units pass
model_facts pass    time_order pass    time_bounds pass    year_covered pass    coordinates pass
```

If you add a variable later, write a file for it here too. Otherwise `files_found` fails, because the kit reads every
variable in the description.

## What a failure looks like

Take the units correction off REcoM's `DIC` and run the kit again:

```
read: DIC 1850: [model] DIC: units '[mmol/m3]' are not CF (brackets); write a units_correction in the model description
```

The line names the check (`read`), the variable and year, the part at fault (`[model]`, the
model description) and what to do. Now put the correction back, but make the test file say
`mmol m-3`, as it would once REcoM is fixed:

```
read: DIC 1850: [model] DIC: correction expects the file to say '[mmol/m3]', it says 'mmol m-3'; check the correction is still needed
```

## One test per fact found the hard way

The conformance test checks what every plugin must do. Each fact you learn about your model
gets its own test too, so it can't come undone. AWI-ESM3 has a few:

- Sea-ice files are written with the ice-free nodes missing, as FESOM writes them. The test
  checks that `siconc` comes out as 0 there, in percent.
- Every grid has a `description`. One lost it once and nobody noticed, because nothing else
  needs it:

    ```python
    def test_every_grid_is_described():
        # The written files' global `grid` attribute; core3 lost its description once, unnoticed.
        assert [name for name, grid in sorted(MODEL.grids.items()) if not grid.description] == []
    ```

- A mesh with other levels, other centres or another number of nodes is refused, and so is a
  surface file whose layer isn't the mesh's top layer. Each is a wrong mesh, caught before it
  can put the data in the wrong place.

The helper is also where you keep the model's quirks on purpose. If you "fix" a quirk in the
test files, the reader stops being tested against it.

!!! tip "Running the kit on real output"
    `check_reader` works on real output as well. That helps when the plugin meets a new setup:

    ```python
    check_reader(model, Path("/work/.../outdata"), [1850], variables=["2t"])
    ```

    It reads attributes and coordinates only, so it is cheap even on full-size files.

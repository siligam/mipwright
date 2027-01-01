# 3. The reader

The reader is the only place where model code lives. It opens the model's files and returns
them in mipwright's **canonical form**: one layout, the same for every model. Recipes,
finishing and writing only ever see that form, so model names and quirks stop at the reader.

A reader has a `name` and one method:

```python
def read(self, files, variables, geometry) -> xr.Dataset: ...
```

`files` are the files for one stretch of time, `variables` are the model variables wanted from
them (with the facts the description gives), and `geometry` is what the grid provider built
(empty for grids that are in the files).

## From XIOS names to canonical form

Most of AWI-ESM3's reader is renaming. XIOS has its own names for time, levels and cells, and
the canonical form gives each a fixed name by its role:

<figure class="mw-figure">
--8<-- "i6-canonical-form.svg"
<figcaption>What AWI-ESM3's XIOS reader does, by role. Most rows are renames. A few things are
dropped, and a few are added from the model description.</figcaption>
</figure>

[Canonical form](../reference/canonical-form.md) in the reference lists every canonical name.

The rows that aren't plain renames are the interesting ones:

- **Pressure levels.** XIOS marks them `positive: up`, which is wrong for pressure. The reader
  sets `positive: down` and the `level_kind` from the description.
- **FESOM's surface files.** These hold only the uppermost layer, on a one-layer `nz_sfc`. The
  reader drops that dimension, so the field is a surface field with no level. First it checks
  that the layer's depth is the mesh's top layer.
- **FESOM's files around 200 m.** These hold two layers of the mesh, on `nz_200`. The reader checks that
  they are neighbours in the mesh and gives them the mesh's depths and bounds, so a recipe can take
  the value between them.
- **Time method.** XIOS writes how it sampled each field (`online_operation`). The reader
  turns that into the canonical `time_method`: `average` is `mean`, `instant` is `point`.
- **Units.** They come from the file, unless the description fills or corrects them. When the
  units don't come from the file, `units_source` and `units_note` say where they came from, and
  the run record keeps that.

## The rules every reader follows

- **Lazy.** Open the files with xarray and keep the data as dask arrays. `read` must not
  compute. AWI-ESM3's reader makes one chunk per time step, so joining years reads no data.
  For files xarray can't open, such as text tables, make a dask array for each file with
  `dask.delayed`, and keep no values from the check at opening. `lpj_guess.py` does it this way.
- **Many small pieces are slow on a parallel file system.** A file with a chunk per hour is read in
  8760 pieces a year. AWI-ESM3's reader (`read_ahead`) first reads such a file once from front to
  back, so that the pieces come from the system's cache: more than twice as fast on Levante. Look at
  `chunksizes` in the variable's encoding.
- **Never change the opened dataset.** Copy before you set attributes or encodings.
- **Drop the model's attributes and on-disk encodings.** Keep only the time calendar.
  mipwright writes the attributes CMIP wants, from the CMIP7 tables.
- **Compare the files before you join them.** `xr.concat` can take units, cells and corners from the first
  file without looking at the others, and mipwright only sees the result. `same_in_every_file`
  from `mipwright.model` refuses files that differ, and lists how
  ([ADR 0068](../adr/0068-files-that-are-joined-agree.md)).
- **Units through `mipwright.units.resolve`.** Pass it the file's units and the description's
  `units` and `units_correction`. It applies the rules from [step 2](model.md) and says where
  the result came from.
- **Carry the model facts.** Copy `accumulated` from the description onto the data variable, and
  the file's time method to `time_method`. A `mask` is the run's job, not yours.
- **Coordinates in degrees.** If your model writes radians, convert centres and corners. A run
  refuses a global grid in radians.
- **End with `canonical.require(ds, "the <name> reader")`.** It lists every way the dataset
  isn't canonical, all at once.

The [Python reference](../reference/python.md#helpers) lists what you can import from mipwright for this.
Everything that isn't on that page is internal and may change.

!!! warning "Merging loses attributes"
    AWI-ESM3's reader reads each variable on its own, then merges them into one dataset. The
    merge drops every variable's attributes, so the reader puts them back afterwards. Without
    that step, units and model facts disappear without an error.

## Grids from mesh files

FESOM's files have its nodes, but not the level bounds, and their cells are open at the coast.
The `fesom_mesh` grid provider reads the mesh files from the grid's `path` (which the run file gives, in `input.grids`) and returns a
`Geometry`: centres, corners, levels and their bounds, all with canonical names. The reader then
takes level bounds and cells from it, and checks that the mesh's levels and centres match the
file's. A mesh from another setup fails here, with a message that ends "(wrong mesh?)".

FESOM's mesh file has the triangles as lists of three nodes. The `fesom_triangles` provider makes cells
of them. Look at two things in a mesh of your own: CF wants a cell's corners anticlockwise, seen from
above, and FESOM lists them clockwise; and the middle of a cell across the date line or near a pole
isn't the mean of its corners' longitudes.

Every file names the variable with the area of its cells, so write one for each grid that has outputs. Take the
areas that the model calculates with, if it has them. OpenIFS's are not in its output, and `openifs_cells`
calculates them from the edges of the cells.

Files can lack even more. LPJ-GUESS writes a row of text for each point with land, and nothing
about the other cells or the corners. The `openifs_cells` provider takes both from a file of the
atmosphere, which has the same cells. The reader puts each row into its cell and refuses a point
that isn't the centre of one.

OpenIFS's files on model levels only number them, 1 to 91. The coefficients of their formula are in a table that comes
with the model's input. The `openifs_levels` provider reads it and returns the levels, their bounds and the terms
[`level_term_ap` and `level_term_b`](../reference/canonical-form.md#levels-with-a-formula). The reader puts them in the place of
the numbers, and refuses a table with another number of levels.

OpenIFS writes nothing at the edges between these levels, but CMIP asks for the pressure there (`phalf`). The provider
`openifs_edges` gives the two coefficients as fields of its grid, `edge_ap` and `edge_b`, and the recipe makes the pressure:
``edge_ap + edge_b * time_mean(`sp@oifs_1h_edges`)``.

Some of these files have a column for each land use type, `psl crp pst urb`, or for each soil pool. The reader gets the stream's
[`categories`](model.md#streams) in `variable.categories`, finds each column by its name in the header, and gives CMIP's names
in the canonical `category`.

Others have a column for each layer of the soil, `Depth0.1 Depth0.2 ...`, named by the depth where it ends. For a variable
with `level_kind: depth`, the reader makes the canonical `level` and `level_bounds` from these names.

And some have a row for each day. The stream says `frequency: day`, so the reader expects the day of the year in the
fourth column, and refuses a file in which a point lacks a day. Five years are 890 MB of text, so it is read in pieces.

With `frequency: yr`, a row is a year, with a column for each land use type. LPJ-GUESS writes these files after the last day
of the year, so they hold the state at its end. The stream says `time_method: point`, and the reader stamps them at
00:00 on January 1 of the next year ([ADR 0096](../adr/0096-the-state-at-the-end-of-a-year.md)). For a yearly snapshot, mipwright refuses any other stamp.

The provider also gives the grid's `fields` (`cell_area`, `level_thickness`, ...) for recipes:
alone for fixed fields, or together with variables.

## Time: where the stamp sits

XIOS makes time easy. It stamps a mean in the middle of its interval and writes the interval's
bounds, so the reader only renames them. Not every model does that, so find out which instant
your model stamps a mean at.

!!! note "If your model stamps a mean at the end of its interval"
    Some models stamp a mean at the end of the interval it covers and write no bounds. The step
    stamped February 1st is then January. The reader has to rebuild the bounds: take the
    interval from the stamps (a calendar month, or the constant gap between steps), set bounds
    `[stamp - interval, stamp]` and put the time in the middle. A single step, or uneven gaps,
    can't tell the interval. That has to be an error, never a guess.

    To find out which convention a model uses, look at a field with a strong annual cycle whose
    timing you know, such as incoming solar radiation at the top of the atmosphere. If
    January's values show up under the February stamp, the stamp is at the end.

!!! note "Instantaneous values"
    A snapshot is stamped at its instant, so time stays the stamp and there are no bounds. Say
    `time_method: point` on its stream, unless the file says it. The run checks each input's
    time method against the output's `cell_methods`, so monthly snapshots can't become a
    monthly mean.

    Look for bounds in the files all the same. XIOS writes them for snapshots too, with both ends
    equal to the instant. The reader drops those. Bounds that do span an interval contradict a
    snapshot, so it keeps them, and the run refuses the input.

## Finding a year's files

By default, the files for a year are the stream's `files` pattern with `{year}` filled in, and
the variable's name in the files for `{variable}`:
`oifs/atm_remapped_1m_2t_1850-1850.nc`. That works whenever each file holds one calendar year,
and it is all that XIOS's means need.

!!! note "If `{year}` can't name a year's files"
    Some models name their files after a date, and setups differ in what that date is. With a
    mean stamped at the end of its interval, December of one year is also in the next year's
    first file, and a snapshot stamped at the end of its step puts January 1st, 00:00 into the
    file of the year before. Then the reader implements `FileFinder` as well:

    ```python
    def files(self, variable, directory, year) -> list[Path]: ...
    ```

    Let the file names narrow down the candidates, and the stamps inside decide. If a file you
    expect is missing, return it anyway: the run then reports it missing, instead of quietly
    reading less.

    AWI-ESM3's snapshots are the second case. Its reader looks into the file of the year before
    and adds it only if it holds snapshots and its last stamp lies in the year asked for. That
    file is never reported missing: a simulation's first year has none before it. The run cuts
    the steps it doesn't need.

    LPJ-GUESS has a folder for each five years. Its reader looks for the folder whose first and last
    year are around the year asked for.

!!! success "The kit checks"
    `check_reader` reads every variable for every year you give it and checks:

    | check | what it means |
    |-------|---------------|
    | `files_found` | the files for the year exist |
    | `read` | the reader reads them without an error |
    | `canonical` | the dataset is canonical, its layout is the grid's, and its coordinates aren't in radians |
    | `lazy` | `read` loaded no data into memory |
    | `units` | every unit parses, and units not from the file say why |
    | `model_facts` | `accumulated` and `categories` reach the data, and the file's calendar and time method are the description's |
    | `time_order` | time stamps strictly increase |
    | `time_bounds` | each step lies in its bounds, the intervals join without gaps, and only snapshots go without bounds |
    | `year_covered` | the data covers the whole year, January 1st to January 1st; without time bounds, no step is missing |
    | `coordinates` | latitudes, longitudes and corners are in range |

    A reader that misses the December file fails `year_covered` with "ends 1990-12-01, before
    1991-01-01". The checks read attributes and coordinates only, never data values, so they
    are cheap even on full-size files.

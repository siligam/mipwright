"""The LPJ-GUESS reader: the vegetation model's text tables to mipwright's canonical form.

What LPJ-GUESS writes in AWI-ESM3 and what this reader does with it:

- a folder for each few years (``19900101-19941231``), named by its first and last day. ``files``
  finds the one that holds a year. ``{period}`` in a stream's ``files`` stands for it.
- a file per variable, with a row for each point and year: ``Lon Lat Year Jan ... Dec``. The name
  of the variable is in the file's name only.
- with a value for each land use type or soil pool, a row for each point and month: ``Lon Lat Year
  Mth psl crp pst urb``. The stream's ``categories`` say what the columns mean. They are found by
  their names in the header.
- with a value for each soil layer, the same with ``Depth0.1 Depth0.2 ...``: the depth in metres
  where each layer ends. The next one starts there, the first one at the surface. A variable with
  ``level_kind: depth`` is read this way, and gets the layers from the header.
- in a stream with ``frequency: yr``, a row for each point and year: ``Lon Lat Year psl crp pst
  urb``, with the stream's ``categories``. Without them, or with soil layers, it is refused. Only
  ``time_method: point`` is read: LPJ-GUESS writes these tables after the last day of the year, so
  a value is the state at its end. It is stamped there, at 00:00 on January 1 of the next year.
- in a stream with ``frequency: day``, a row for each point and day: ``Lon Lat Year Day Total``, the
  days counted from 1; for a variable with soil layers a column for each, as in the monthly files.
  Categories are refused there.
- another layout is refused.
- the rows are in no order that holds through the file, so each is placed by its own numbers.
- only points with land are written. Each is the centre of a cell of OpenIFS's native grid, which
  comes from the grid's geometry (``openifs_cells``). A point without a cell is an error, and a
  cell without a point has a missing value.
- each month or day is stamped in its middle and has its bounds, in the standard calendar.
- a stream with ``time_method: point`` has no bounds. The stamp stays in the middle of the month,
  where the official checker accepts it, so this is only for what doesn't change within a month.
- there are no units and no time method in the files. The model description says both.

A table has to be read whole to know what is in it: five years are 8 to 14 MB of text, with land use
types 72 MB, with soil layers 115 MB, with daily values 890 MB, with daily values in soil layers
3.5 GB. So each file is read twice: when it is opened, one file after the other, to check it and to
learn its years, and again when its values are needed. In between only the years are kept, so a long
run needs little more memory than a short one. Daily values are read in pieces, and are put on all
cells of the grid one day at a time.
"""

import re
from collections.abc import Hashable, Sequence
from datetime import timedelta
from functools import partial
from pathlib import Path

import cftime
import dask
import dask.array
import numpy as np
import pandas as pd
import xarray as xr

from mipwright import canonical
from mipwright.errors import MipwrightError
from mipwright.model import Geometry, ModelVariable
from mipwright.units import resolve

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTHLY = ("Lon", "Lat", "Year", *MONTHS)
BY_MONTH = ("Lon", "Lat", "Year", "Mth")  # then a column for each category or soil layer
BY_YEAR = ("Lon", "Lat", "Year")  # then a column for each category
BY_DAY = ("Lon", "Lat", "Year", "Day")  # then Total, or a column for each soil layer
ROWS = 2_000_000  # of a daily file at a time
LAYER = re.compile(r"Depth(\d+(?:\.\d+)?)")
PERIOD = "{period}"
FOLDER = re.compile(r"(\d{4})0101-(\d{4})1231")
NANOSECONDS = (1678, 2261)  # the first and last whole year of datetime64[ns]
TOLERANCE = (
    1e-3  # degrees. The text has 6 decimals, OpenIFS's centres are float32; cells are 0.9 apart
)


def table(path: Path, columns: Sequence[str], first: int = 4) -> np.ndarray:
    """The numbers of a file with these ``columns``, in this order. The ``first`` ones have to be
    the first in the file as well; the others may be in another order there."""
    try:
        with path.open(encoding="ascii") as file:
            header = tuple(file.readline().split())
            if header[:first] != tuple(columns[:first]) or sorted(header) != sorted(columns):
                raise MipwrightError(
                    "model",
                    f"{path}: its columns are {' '.join(header) or 'missing'}; this reader knows "
                    f"{' '.join(columns)}",
                )
            lines = file.readlines()
            if not lines:
                raise MipwrightError("model", f"{path}: has no rows")
            rows = np.loadtxt(lines, ndmin=2)
    except (OSError, ValueError) as err:
        raise MipwrightError("model", f"can't read {path}: {err}") from err
    if rows.shape[1] != len(columns):
        raise MipwrightError(
            "model", f"{path}: {rows.shape[1]} numbers in a row, the header has {len(columns)}"
        )
    if not np.isfinite(rows).all():
        raise MipwrightError("model", f"{path}: has values that aren't numbers")
    return rows[:, [header.index(c) for c in columns]]


def cells_of(points: np.ndarray, geometry: xr.Dataset, path: Path) -> np.ndarray:
    """The index of the grid's cell for each of ``points`` (longitude, latitude)."""
    lat, lon = (np.asarray(geometry[n].values, "float64") for n in (canonical.LAT, canonical.LON))
    north = np.argsort(lat, kind="stable")
    found = np.full(len(points), -1)
    for row in np.unique(points[:, 1]):
        near = north[slice(*np.searchsorted(lat[north], [row - TOLERANCE, row + TOLERANCE]))]
        here = np.flatnonzero(points[:, 1] == row)
        if near.size:
            apart = np.abs((points[here, 0][:, None] - lon[near] + 180) % 360 - 180)
            best = apart.argmin(axis=1)
            fits = apart[np.arange(here.size), best] <= TOLERANCE
            found[here[fits]] = near[best[fits]]
    lost = points[found < 0]
    if lost.size:
        raise MipwrightError(
            "model",
            f"{path}: {len(lost)} of {len(points)} points are not the centre of a cell "
            "(wrong grid?)",
            tuple(f"longitude {x:g}, latitude {y:g}" for x, y in lost[:5]),
        )
    if np.unique(found).size != found.size:
        raise MipwrightError("model", f"{path}: several points are in the same cell")
    return found


def monthly(
    path: Path, geometry: xr.Dataset, columns: Sequence[str], *, yearly: bool = False
) -> tuple[np.ndarray, np.ndarray]:
    """The years in the file, and its values by month and cell; by month, column and cell if there
    are ``columns`` (categories or soil layers), in their order. ``yearly``: a file with one value a
    year for each of ``columns``, by year, column and cell."""
    if yearly:
        rows = table(path, (*BY_YEAR, *columns), first=len(BY_YEAR))
    else:
        rows = table(path, (*BY_MONTH, *columns) if columns else MONTHLY)
    if columns and not yearly:
        rows = by_year(path, rows)
    points, point = np.unique(rows[:, :2], axis=0, return_inverse=True)
    years, year = np.unique(rows[:, 2].astype("int64"), return_inverse=True)
    times = np.zeros((years.size, len(points)), int)
    np.add.at(times, (year, point), 1)
    if (times != 1).any():
        raise MipwrightError(
            "model",
            f"{path}: {np.count_nonzero(times == 0)} points without a row for one of the years, "
            f"{np.count_nonzero(times > 1)} with several",
        )
    each = (1 if yearly else len(MONTHS), *([len(columns)] if columns else []))
    values = np.full((years.size, *each, geometry.sizes[canonical.CELL]), np.nan)
    values[year, ..., cells_of(points, geometry, path)[point]] = rows[:, 3:].reshape(-1, *each)
    return years, values.reshape(-1, *values.shape[2:])


def values_again(
    path: Path, geometry: xr.Dataset, columns: Sequence[str], years: np.ndarray, yearly: bool
) -> np.ndarray:
    """The values of a file that was checked before (``monthly``), when they are needed."""
    now, values = monthly(path, geometry, columns, yearly=yearly)
    if not np.array_equal(now, years):
        raise MipwrightError("model", f"{path}: has other years than when it was opened")
    return values


def opened(
    path: Path, geometry: xr.Dataset, columns: Sequence[str], *, yearly: bool = False
) -> tuple[np.ndarray, dask.array.Array]:
    """The years in the file, and its values as a dask array of one chunk, read when needed."""
    years, values = monthly(path, geometry, columns, yearly=yearly)
    again = partial(values_again, path, geometry, columns, years, yearly)
    later = dask.delayed(again, pure=False)()
    return years, dask.array.from_delayed(later, values.shape, values.dtype)


def days_in(year: int) -> int:
    """How many days ``year`` has in the standard calendar.

    >>> days_in(1900), days_in(1992)
    (365, 366)
    """
    return (cftime.DatetimeGregorian(year + 1, 1, 1) - cftime.DatetimeGregorian(year, 1, 1)).days


def daily(
    path: Path, geometry: xr.Dataset, columns: Sequence[str] = ()
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The years in the file, the cells that have a point, and the values by day and these cells;
    by day, column and cell if there are ``columns`` (soil layers), in their order."""
    layout = (*BY_DAY, *(columns or ("Total",)))
    places, pieces = [], []
    try:
        with path.open(encoding="ascii") as file:
            header = tuple(file.readline().split())
            if header[:4] != BY_DAY or sorted(header) != sorted(layout):
                raise MipwrightError(
                    "model",
                    f"{path}: its columns are {' '.join(header) or 'missing'}; this reader knows "
                    f"{' '.join(layout)}",
                )
            order = [header.index(c) for c in layout[4:]]
            types: dict[Hashable, str] = dict.fromkeys(range(len(header)), "float64")
            types |= {2: "int64", 3: "int64"}
            for rows in pd.read_csv(file, sep=r"\s+", header=None, dtype=types, chunksize=ROWS):
                if rows.shape[1] != len(header):
                    raise MipwrightError(
                        "model",
                        f"{path}: {rows.shape[1]} numbers in a row, the header has {len(header)}",
                    )
                lon, lat, year, day = (rows[c].to_numpy() for c in range(4))
                block = rows[order].to_numpy()
                if not all(np.isfinite(v).all() for v in (lon, lat, block)):
                    raise MipwrightError("model", f"{path}: has values that aren't numbers")
                points, point = np.unique(lon + 1j * lat, return_inverse=True)
                cell = cells_of(np.column_stack([points.real, points.imag]), geometry, path)
                places.append([v.astype("int32") for v in (cell[point], year, day)])
                pieces.append(block)
    except pd.errors.EmptyDataError as err:
        raise MipwrightError("model", f"{path}: has no rows") from err
    except (OSError, ValueError) as err:
        raise MipwrightError("model", f"can't read {path}: {err}") from err
    cell, year, day = (np.concatenate(column) for column in zip(*places, strict=True))
    years, which = np.unique(year, return_inverse=True)
    lengths = np.array([days_in(y) for y in years.tolist()])
    cells, place = np.unique(cell, return_inverse=True)
    time = (np.cumsum(lengths) - lengths)[which] + day - 1
    shape = (int(lengths.sum()), len(order), cells.size)
    count = shape[0] * cells.size
    if (
        (day < 1).any()
        or (day > lengths[which]).any()
        or day.size != count
        or (np.bincount(time * cells.size + place, minlength=count) != 1).any()
    ):
        raise MipwrightError("model", f"{path}: a point doesn't have each day of a year once")
    values = np.empty(shape)
    end = day.size
    while pieces:  # from the last one, and each is let go: together they are as large as the result
        block = pieces.pop()
        here = slice(end - len(block), end)
        values[time[here], :, place[here]] = block
        end = here.start
    return years, cells, values if columns else values[:, 0]


def days_again(
    path: Path,
    geometry: xr.Dataset,
    columns: Sequence[str],
    years: np.ndarray,
    cells: np.ndarray,
) -> np.ndarray:
    """The values of a daily file that was checked before (``daily``), when they are needed."""
    now, here, values = daily(path, geometry, columns)
    if not (np.array_equal(now, years) and np.array_equal(here, cells)):
        raise MipwrightError("model", f"{path}: has other years or points than when it was opened")
    return values


def on_cells(values: np.ndarray, cells: np.ndarray, size: int) -> np.ndarray:
    """``values``, whose last dimension is ``cells``, on all ``size`` cells of the grid, missing in
    the others."""
    whole = np.full((*values.shape[:-1], size), np.nan)
    whole[..., cells] = values
    return whole


def opened_days(
    path: Path, geometry: xr.Dataset, columns: Sequence[str]
) -> tuple[np.ndarray, dask.array.Array]:
    """The years in a daily file, and its values as a dask array with a chunk for each day. The
    file is read once for all of them, when they are needed."""
    years, cells, values = daily(path, geometry, columns)
    again = partial(days_again, path, geometry, columns, years, cells)
    later = dask.delayed(again, pure=False)()
    days = dask.array.from_delayed(later, values.shape, values.dtype).rechunk({0: 1})
    size = geometry.sizes[canonical.CELL]
    chunks = (*days.chunks[:-1], (size,))
    return years, days.map_blocks(on_cells, cells, size, chunks=chunks, dtype=values.dtype)


def by_year(path: Path, rows: np.ndarray) -> np.ndarray:
    """Rows of one month (``Lon Lat Year Mth`` and the columns) as rows of one year: ``Lon Lat
    Year``, then all columns of January, all of February and so on."""
    rows = rows[np.lexsort(rows[:, [3, 2, 1, 0]].T)]  # by point, year and month
    year, months = rows[:: len(MONTHS), :3], np.arange(1, len(MONTHS) + 1)
    each = np.column_stack([np.repeat(year, len(months), axis=0), np.tile(months, len(year))])
    if not np.array_equal(rows[:, :4], each):
        raise MipwrightError("model", f"{path}: a point doesn't have each month of a year once")
    return np.concatenate([year, rows[:, 4:].reshape(len(year), -1)], axis=1)


def months_of(years: np.ndarray) -> np.ndarray:
    """First and last instant of each month of ``years``: numpy dates, or cftime ones if a year is
    outside what numpy's nanoseconds can hold, as xarray does it for netCDF files."""
    if years.min() < NANOSECONDS[0] or years.max() > NANOSECONDS[1]:
        edges = [
            [(y, m, 1), (y + m // 12, m % 12 + 1, 1)]
            for y in years.tolist()
            for m in range(1, len(MONTHS) + 1)
        ]
        dates = [[cftime.DatetimeGregorian(*day) for day in month] for month in edges]
        return np.array(dates, dtype=object)
    first = (years[:, None] - 1970) * 12 + np.arange(len(MONTHS))
    edges = np.stack([first.ravel(), first.ravel() + 1], axis=1)
    return edges.astype("datetime64[M]").astype("datetime64[ns]")


def days_of(years: np.ndarray) -> np.ndarray:
    """First and last instant of each day of ``years``, of the same kind as in ``months_of``."""
    if years.min() < NANOSECONDS[0] or years.max() > NANOSECONDS[1]:
        first = [
            cftime.DatetimeGregorian(y, 1, 1) + timedelta(days=d)
            for y in years.tolist()
            for d in range(days_in(y))
        ]
        return np.array([(day, day + timedelta(days=1)) for day in first], dtype=object)
    first = np.concatenate(
        [np.arange(f"{y}-01-01", f"{y + 1}-01-01", dtype="datetime64[D]") for y in years.tolist()]
    )
    return np.stack([first, first + np.timedelta64(1, "D")], axis=1).astype("datetime64[ns]")


def years_of(years: np.ndarray) -> np.ndarray:
    """First and last instant of each of ``years``, of the same kind as in ``months_of``."""
    months = months_of(years).reshape(years.size, len(MONTHS), 2)
    return np.stack([months[:, 0, 0], months[:, -1, 1]], axis=1)


def middle_of(bounds: np.ndarray) -> np.ndarray:
    """The instant in the middle of each interval."""
    return bounds[:, 0] + (bounds[:, 1] - bounds[:, 0]) // 2


def layers(paths: Sequence[Path]) -> dict[str, float]:
    """The soil layers in the header of the files: the name of each column, and the depth in metres
    where the layer ends; from the surface down."""
    found = []
    for path in paths:
        try:
            with path.open(encoding="ascii") as file:
                names = file.readline().split()[len(BY_MONTH) :]
        except (OSError, ValueError) as err:
            raise MipwrightError("model", f"can't read {path}: {err}") from err
        ends = {name: float(m[1]) for name in names if (m := LAYER.fullmatch(name))}
        if not ends or len(ends) < len(names) or min(ends.values()) <= 0:
            raise MipwrightError(
                "model",
                f"{path}: its columns are not soil layers (Depth0.1 Depth0.2 ...): "
                f"{' '.join(names) or 'none'}",
            )
        found.append(dict(sorted(ends.items(), key=lambda e: e[1])))
    if any(f != found[0] for f in found):
        raise MipwrightError(
            "model", "the files have different soil layers", tuple(map(str, paths))
        )
    return found[0]


def read_variable(
    variable: ModelVariable, paths: Sequence[Path], geometry: xr.Dataset
) -> xr.Dataset:
    """One variable from its files, in canonical form, without the cells."""
    each_day, yearly = variable.frequency == "day", variable.frequency == "yr"
    if each_day and variable.categories:
        raise MipwrightError("model", f"{variable.name}: this reader takes no categories by day")
    if yearly and (not variable.categories or variable.time_method != "point"):
        raise MipwrightError(
            "model",
            f"{variable.name}: this reader takes a yearly file only with categories and "
            "time_method: point, the state at the end of the year",
        )
    ends = layers(paths) if variable.level_kind == "depth" else {}
    if ends and variable.categories:
        raise MipwrightError(
            "model", f"{variable.name}: this reader takes categories or soil layers, not both"
        )
    if each_day:
        found = [opened_days(path, geometry, tuple(ends)) for path in paths]
    else:
        names = tuple(ends or variable.categories)
        found = [opened(path, geometry, names, yearly=yearly) for path in paths]
    years = np.concatenate([y for y, _ in found])
    if np.unique(years).size != years.size:
        raise MipwrightError(
            "model", f"{variable.name}: a year is in several files", tuple(map(str, paths))
        )
    spans = days_of if each_day else years_of if yearly else months_of
    bounds = spans(years)
    units = resolve(variable.name, None, variable.units, variable.units_correction)
    attrs = {"units": units.units, "units_source": units.source, "units_note": units.note}
    if variable.accumulated:
        attrs[canonical.ACCUMULATED] = variable.accumulated
    values = dask.array.concatenate([v for _, v in found])
    over = (canonical.LEVEL,) if ends else (canonical.CATEGORY,) if variable.categories else ()
    ds = xr.Dataset(
        {
            variable.name: ((canonical.TIME, *over, canonical.CELL), values, attrs),
            canonical.TIME_BOUNDS: ((canonical.TIME, canonical.BOUND), bounds),
        },
        coords={canonical.TIME: bounds[:, 1] if yearly else middle_of(bounds)},
    ).sortby(canonical.TIME)
    if variable.time_method == "point":
        ds = ds.drop_vars(canonical.TIME_BOUNDS)
    if variable.categories:
        ds = ds.assign_coords({canonical.CATEGORY: list(variable.categories.values())})
    if ends:
        edges = np.array([0.0, *ends.values()])
        layer = np.stack([edges[:-1], edges[1:]], axis=1)
        about = {"units": "m", "positive": "down", "level_kind": variable.level_kind}
        middle = layer.mean(axis=1).round(6)  # 0.15, not 0.15000000000000002
        ds = ds.assign_coords({canonical.LEVEL: (canonical.LEVEL, middle, about)})
        ds[canonical.LEVEL_BOUNDS] = ((canonical.LEVEL, canonical.BOUND), layer)
    for name in sorted({canonical.TIME, canonical.TIME_BOUNDS} & set(ds.variables)):
        ds[name].encoding = {"calendar": "standard"}
    return ds.assign({variable.name: ds[variable.name].chunk({canonical.TIME: 1})})


class LpjGuessReader:
    """Registered as ``lpj_guess`` under ``mipwright.readers``."""

    name = "lpj_guess"

    def files(self, variable: ModelVariable, directory: Path, year: int) -> list[Path]:
        """The file in the folder whose years hold ``year`` (``FileFinder``)."""
        before, found, after = variable.files.partition(PERIOD)
        if not found:
            raise MipwrightError(
                "model", f"{variable.name}: files {variable.files!r} has no {PERIOD}"
            )
        parent, after = directory / before, after.lstrip("/")
        folders = sorted(parent.iterdir()) if parent.is_dir() else []
        named = [(FOLDER.fullmatch(f.name), f) for f in folders]
        holding = [f for m, f in named if m and int(m[1]) <= year <= int(m[2])]
        if len(holding) > 1:
            raise MipwrightError(
                "model", f"{variable.name}: {year} is in several folders", tuple(map(str, holding))
            )
        return [(holding[0] if holding else parent / f"<folder with {year}>") / after]

    def read(
        self, files: Sequence[Path], variables: Sequence[ModelVariable], geometry: Geometry
    ) -> xr.Dataset:
        """The variables on all cells of the grid, in canonical form."""
        if canonical.CELL not in geometry.coords.dims:
            raise MipwrightError(
                "model",
                "LPJ-GUESS's files have no cells; its grid needs the provider openifs_cells",
            )
        by_variable = {
            v.name: (v, sorted(f for f in files if f.name == Path(v.files).name)) for v in variables
        }
        empty = sorted(name for name, (_, paths) in by_variable.items() if not paths)
        if empty:
            raise MipwrightError("model", f"no file is named like {', '.join(empty)}")
        read = [
            read_variable(v, paths, geometry.coords)
            for _, (v, paths) in sorted(by_variable.items())
        ]
        try:
            data = xr.merge(read, join="exact", compat="no_conflicts", combine_attrs="override")
        except xr.AlignmentError as err:
            raise MipwrightError(
                "model", f"the files of {', '.join(sorted(by_variable))} don't have the same years"
            ) from err
        data = data.assign_coords({n: c.variable for n, c in geometry.coords.coords.items()})
        return canonical.require(data, "the lpj_guess reader")


READER = LpjGuessReader()

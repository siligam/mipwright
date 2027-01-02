# 101. The files a grid is read from

Status: accepted, 2027-01-02. Extends ADR 48.

Context: the run record has the size and date of each file an output is made from, so that `status` and `run --missing` notice when one was
replaced. Of a grid in a folder, these are the files directly in the folder, because only the grid's provider knows which of them it
reads. Two providers of AWI-ESM3 take a folder whose files are in folders of their own: the run's `outdata` for LPJ-GUESS's soil layers, and
OpenIFS's input for the gases on model levels. None of their files were in the record. A replaced climatology left the output `done`.

There was a second gap. An output can be made from several grids, such as `co2mass` from the cells and from CMIP's CO2. The record only had the
path of the output's own grid. If the run file named another file for one of the others, the output stayed `done`, and `run --missing` kept it.

Decision:

- **A grid provider can say which files it reads**: `grid_files(grid)` returns their paths. It is optional, and it doesn't open a file, since `status`
  asks it too. A file that isn't there can be in the list.
- **The record has the size and date of these files**, and of no others in the folder.
- **Without it, they are what they were**: the file at the path, or every file directly in the folder.
- **The record has the list for every grid with a path**, as `grid_files`, not only for the output's own. An output is out of date if a grid would be read
  from other files now, and if one of them is gone or is there for the first time.

Rejected: all files in the folder and the folders in it. An `outdata` can have many thousands, most of them have nothing to do with the grid, and
each one that is added would make the output out of date.

Rejected: `files` as the name. A reader can have a method `files` with other arguments, and one class can be both.

Rejected: a path for each file in the run file. Whoever writes it would have to know how the provider works, for files whose place in the folder
never changes.

Consequences: a provider that takes a folder with folders in it should have `grid_files`. Nothing checks that what it says is all it reads.

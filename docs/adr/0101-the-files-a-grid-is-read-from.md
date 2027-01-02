# 101. The files a grid is read from

Status: proposed, 2027-01-02. Extends ADR 48.

Context: the run record has the size and date of each file an output is made from, so that `status` and `run --missing` notice when one was
replaced. Of a grid in a folder, these are the files directly in the folder, because only the grid's provider knows which of them it
reads. Two providers of AWI-ESM3 take a folder whose files are in folders of their own: the run's `outdata` for LPJ-GUESS's soil layers, and
OpenIFS's input for the gases on model levels. None of their files were in the record. A replaced climatology left the output `done`.

Decision:

- **A grid provider can say which files it reads**: `files(grid)` returns their paths. It is optional, and it doesn't open a file, since `status`
  asks it too. A file that isn't there can be in the list: whoever opens it says so.
- **The record has the size and date of these files**, and of no others in the folder. The list itself is there as `grid_files`, so an output is out
  of date too if the provider would read other files now.
- **A provider without it stays as it is**: the file at the path, or every file directly in the folder.

Rejected: all files in the folder and the folders in it. An `outdata` can have many thousands, most of them have nothing to do with the grid, and
each one that is added would make the output out of date.

Rejected: a path for each file in the run file. Whoever writes it would have to know how the provider works, for files whose place in the folder
never changes.

Consequences: a provider that takes a folder with folders in it should have `files`. Nothing checks that what it says is all it reads.

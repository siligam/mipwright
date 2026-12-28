# 68. Files that are joined over time must agree

Status: accepted, 2026-12-28

Context: a model writes a file per year, and the reader joins them. xarray took the units, the time method, the cells
and their corners from the first file and didn't look at the others. A later year in degC after one in K, or with its
cells in another order, was written as if nothing had changed. FESOM's cells were compared with the mesh only after
joining, so only those of the first file.

Decision: `same_in_every_file` in `mipwright.model` compares the files of one variable before they are joined: units,
time method, whether there are time bounds, cells, levels and corners. AWI-ESM3's reader for XIOS files calls it. Any
difference refuses the output, and all of them are listed with the files.

- Units may be spelled differently if they mean the same.
- Coordinates must be equal number for number. Those of a regular grid had to be already.
- Corners are left out where the mesh's replace them.

Rejected:

- Converting a later year to the units of the first. A change in the middle of a run needs a person to look at it, and
  the attribute may be what is wrong.
- A check in the core after reading. The core only sees the joined data, where the difference is gone. So each reader
  has to call the function, and the plugin guide says so.

Consequences: the centres and corners of every file are read, not only those of the first. The values are not, so a
field without time that differs between files is still taken from the first.

# 102. Chunks that can be joined

Status: accepted, 2027-01-02. Extends ADR 40.

Context: many people read CMIP data as one virtual Zarr array: a small index says where each chunk is in the netCDF files,
and nothing is copied. Zarr's usual grid has chunks of one size, and only the very last may be cut off. Our files passed
CMIP7's packing check, but the chunk size was the smallest that reaches 4 MiB with at most 64 chunks in the file. Ten
years of monthly data on 192 x 400 cells had chunks of 14 months, so the file ended inside a chunk. VirtualiZarr 2.9.0
refuses to join such files. And since the limit of 64 chunks was applied to each file, a last file of 5 years could have
other chunks than those of 10 years before it.

Decision:

- **The chunk size is chosen for the output, not for each file.**
- **It is rounded up until it divides the time steps of every file but the last**: 14 months become 15, 5 become 6.
- **To twice the size at most.** If nothing up to there divides them, it stays as it was.

The last file doesn't count, because it may end inside a chunk. So a longer run also gets the chunk size of the files it
keeps from the shorter one (ADR 42).

Rejected: only for monthly data. The rule needs no frequency, and it also helps daily data with years of
360 days, and some with years of 365.

Rejected: daily chunks of one size in the standard calendar. Years have 365 or 366 days, and only 1 divides both. That
would be far more than 64 chunks. Zarr has an extension for chunks of different sizes, but it isn't supported everywhere yet.

Consequences: a chunk can be up to twice as large, in the file and in memory. Files of earlier versions keep their chunks. If a run
starts in the middle of a block and is made longer later, a first file that is kept can have other chunks than the new
ones. Nothing in the written files is checked for this.

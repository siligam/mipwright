# 40. A long run is written as several files, cut between years

Status: accepted, 2026-12-23

Context: an output was one file, however long the run. The checker wants at most 64 chunks in a file, so
the chunks grew with the run, and only at netCDF's limit of 4.3 GB per chunk was it refused. Long before
that a file is hard to use: 165 years of monthly ocean levels on CORE3 make 82 GB in chunks of 1.3 GB, and
whoever wants one month unpacks a whole chunk. CMIP7's guidance says nothing about the size of files or
where to cut them.

Decision: an output of more than 8 GB, uncompressed, is written as several files.

- 8 GB in 64 chunks makes chunks of about 125 MB.
- Files are cut between years only, in blocks of 100, 50, 20, 10, 5, 2 or 1 years: the longest that fits.
  The blocks are the calendar's (1850-1859, 1860-1869), not counted from the start of the run, so two
  runs of one experiment are cut at the same places.
- A single year is one file, even with more than 8 GB. It is refused only if netCDF can't store its chunks.
- The run is read, checked and finished as a whole, and cut last. Nothing changes at the cuts: no snapshot
  is lost there, as can happen between two run files.
- Each file has a record of its own, with its own mean, minimum and maximum, and `output_files` lists all
  files of the output. That is how `status` knows that one is not there.
- Before the first file is written, the names of all of them must be free, or with `--missing` hold files
  that can stay. If a later one fails, the finished ones stay and `--missing` goes on from there. The output
  has failed until all are there.

Rejected: a key in the run file for the years per file. Nobody has asked for one, and it can be added.
Starting a run for each block of years: a snapshot at midnight of January 1st can be in the file of the year
before, and the check for gaps would end at each block. Cutting at a number of time steps: files would start
in the middle of a year.

Consequences: outputs of more than 8 GB have other file names than before, so `compare` finds them only in
one of the two versions. The record of each file lists the inputs of the whole run. So a run that was made
longer doesn't keep the files of the shorter one. An input that changes while the files are written makes all
of them out of date.

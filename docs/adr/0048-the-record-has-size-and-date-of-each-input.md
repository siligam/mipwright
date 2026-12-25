# 48. The record has the size and date of each input file

Status: accepted, 2026-12-25

Context: `status` and `run --missing` call an input file changed if its date is later than the start of the
output (ADR 33). `rsync -a` and `cp -p` keep a file's date. So a corrected file that is copied into place can be
older than the output made from the wrong one, and the output stays `done`.

Decision: mipwright writes `input_files` into the run record, with the size and the modification time of every
input file and of every file of the grid. Nobody has to fill in anything, and the run file stays as it is:

```json
"input_files": {
  ".../oifs/atm_remapped_1m_2t_1850-1850.nc": {"size": 7372800, "modified": "2026-12-20T10:15:00Z"}
}
```

- Both are taken before the first of the files is opened. A file that changes while the output is made differs
  from its record afterwards.
- An output is out of date if the size or the time of a file differs, in either direction. The message names
  the file, with the old and the new values. This replaces the comparison with the start of the output.
- Of a grid in a folder, every file directly in it counts, as before. One that was added or is gone is a change
  too: only the grid's provider knows which of them it reads.
- For a longer run (ADR 42), only the input files in the old record are compared.
- `compare` lists the files that differ too, if both records have `input_files`. A corrected input is a reason
  for other values.

Records without `input_files` need no rule of their own. They were written by an older mipwright, and other code
already makes an output out of date (ADR 32).

Rejected: keeping the old comparison as well. It adds nothing, and it calls a file changed whose date is in the
future.

Rejected: a hash of a few small pieces of each file, as imohash does. It is fast for any size, but model output
often keeps its size when values change, and a correction of one month or one region can lie between the pieces.
Equal pieces don't prove equal files.

Rejected for now: a checksum of the whole file. Only that can prove that a file was merely touched. But the run
would have to read all its input once more (ADR 33), and a faster hash doesn't help, because the disk is usually
slower than the hash. It could become an option in the run file if touched files turn out to be common.

Consequences:

- A file replaced by one of the same size and the same date, to the second, isn't noticed.
- Reading a file doesn't change its modification time. `touch` does, and so does a copy that doesn't keep the date:
  such a file still counts as changed. At worst an output is made again that didn't need it.
- Moving the input to another folder is still a change, because the record has the paths.
- Each file of a long output lists all input files of the run, now with two values each, so records get longer.

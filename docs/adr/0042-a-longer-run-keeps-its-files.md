# 42. A longer run keeps the files of the shorter one

Status: proposed, 2026-12-23

Context: a long run is written as several files, cut at the calendar's blocks, so that two runs of one
experiment are cut at the same places (ADR 40). But the record of each file lists the inputs of the whole
run. When the model ran on and `input.years` was made longer, `run --missing` found another list of inputs
and refused every file, also those whose years hadn't changed.

Decision: `run --missing` keeps a file of a shorter run if

- all input files in its record are still among the run's, for every input;
- none of the files that were added is one the reader finds for the years in the file's name;
- nothing else differs (ADR 33). What only says how long the run is isn't compared: the input files,
  `output_files`, and the span and number of steps of a `time_mean`, `time_max` or `time_min`.

Whether an input changed since is asked only of the files in the record. The added ones are always newer.

The kept file and its record stay as they are. So the record goes on listing the inputs and files of the
run that wrote it, and `status` finds the files of the longer run in the records of the new ones.

Rejected: listing only a file's own inputs in its record. Files written before would not be kept, and the
record would no longer say what the run had read. Leaving the input files out of the comparison: a file that
was missing for one of these years and has come since would not be noticed.

Consequences: a file whose years change is still refused as being in the way. That is the last one if its
block wasn't full, all of them if the longer run needs shorter blocks, and always an output that is a single
file before and after. This relies on the reader naming every file with data for a year, as it must anyway,
and on operations that don't mix the years. All of mipwright's own are like that. A plugin's operation that
takes, say, the mean of the whole run would give other values in a longer run, and that isn't noticed. A
shorter run doesn't keep the files of a longer one.

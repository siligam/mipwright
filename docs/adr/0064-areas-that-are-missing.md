# 64. A note when the cells' area is missing

Status: accepted, 2026-12-28

Context: a file names the variable with the area or the volume of its cells (`cell_measures`), and CMIP wants that one
once for each grid, as an output of its own. If nobody writes it, every check passes, the official checker's too, since it
looks at one file at a time. Who gets the files can't take a mean from them.

Decision: at the end of `mipwright run` comes a note for each area or volume that the written outputs name and that has
no file on their grid. It says how many outputs name it, and which recipe writes it or that none does.

- There or not is decided by the run records below `output.root`, in every version, with their files.
- It is a note. The run doesn't fail, and the files don't change.
- Where the vocabulary leaves the cells to the model (`--MODEL`), the file has no `cell_measures`. Before, it
  had the placeholder.

Rejected:

- An error. The area may come from somewhere else, or in the next run.
- Writing the area without being asked. The selection says what is written.
- Doing it in `diagnose`, which looks at one output at a time, before anything is written.

Consequences: an area written by another program, or into another folder, is not seen, and the note stays. `run` in
Python gives the outcomes as before, without the note.

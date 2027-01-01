# 99. A value over a step, given at its end

Status: accepted, 2027-01-02.

Context: CMIP7 has the highest waves (`swhmax`) every 3 hours with the cell method `time: point`. A wave model writes the maximum over each 3 hours, with the 3
hours as time bounds. mipwright refuses that, rightly in general: a maximum over a step is not a value at a point in time
([ADR 15](0015-time-methods.md)). But here nobody has a value at a point that would be what the output is for. AWI publishes the maximum, stamped at the end of its 3 hours.

Decision: the model description can say of a variable that each value over a step is given as one at the end of that step.

```yaml
swh_max_3h:
  variable: swh_max
  streams: [waves_3h_max]
  at_end_of_step:
    reason: CMIP7 has the 3-hourly maximum of the waves as a value at a point in time, and the model writes the highest of each 3 hours
```

- After reading, the run puts each value at the end of its step, takes the time bounds away, and treats it as a snapshot from there on. The values stay as they are.
- The end, not the middle, because that is where the other snapshots of the same file set are, and a maximum is known only then.
- Only for steps of some hours. A monthly mean with the stamp of a moment would mislead, and no output asks for it.
- All inputs of a recipe have it or none, because they share their time steps.
- The reason goes into the run record, and `diagnose` shows it. The output needs a note ([ADR 77](0077-a-note-after-the-description.md)) that says what the values are, because its `cell_methods` can't.

The value of the 3 hours that end at 00:00 on January 1 is in the model's file of the year before. A reader has to return that file too, as for snapshots.

Rejected:

- Letting any maximum pass as `time: point`. Then a real mistake, such as a daily maximum in place of a snapshot, would pass too.
- Writing `time: maximum` into the file. It would be true, and the file would no longer be the output that CMIP7 asks for.
- Leaving the output out until the table changes. The values are useful, and the note says what they are.

# 96. The state at the end of a year belongs to that year

Status: accepted, 2027-01-01

Context: CMIP7 asks for the land's carbon and its land use types once a year, as the state at the end of the year
(`time: point`, "end of year values"). The end of 1990 is 24:00 on December 31, which a time axis can only write as
00:00 on 1 January 1991. The official CMIP7 checker accepts a yearly snapshot at 00:00 on January 1 and at no other time.

mipwright counted that instant to 1991, as it does for snapshots every few hours. A run over 1850 to 2021 would then write the
states at the end of 1849 to 2020: the first one is not in the model's output, and the last one that is would be left out.

Decision: for a yearly snapshot, 00:00 on January 1 is the end of a year and not the start of one.

- A run over 1850 to 2021 writes 172 states, those at the end of 1850 to 2021, stamped 1 January 1851 to 1 January 2022.
- **The file name has the years of the stamps**, `1851-2022`. That is CMIP's rule for names, and the checker tests it. So the name is a year
  later than the years of the run. `status` and `run --missing` know it.
- **The reader says when the state was.** mipwright doesn't move a stamp. LPJ-GUESS writes its yearly tables after the last day
  of the year, so its reader stamps them at the end.
- Snapshots every month, 6 hours or less stay as they are: 00:00 on January 1 is the first one of its year.

In CMIP6, IPSL-CM6A-LR stamped and named these files the same way (`1851-2015`), and CESM2 stamped them on January 1 as well.

Rejected:

- The stamp at the start of the year, 1 January 1990 for the end of 1990. The checker takes it as well, because it can't know which year is
  meant. But it is a year off: whoever compares the carbon with the fluxes of the year gets the wrong difference.
- Noon on December 31. It stays in the year, but the checker refuses it.
- The years of the run in the file name. The name would differ from the time in the file, which the checker refuses.

Consequences: a run file with other years than the last one still finds its own files. Whoever looks for 1990 in the file names finds the
state at the end of 1989 there. All five yearly snapshots of the data request ask for the end of the year.

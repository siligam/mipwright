# 84. Means over ten years

Status: accepted, 2026-12-30

Context: CMIP7 asks for eleven ocean outputs every ten years (`dec`), such as temperature, salinity and the thickness of the
layers. mipwright knew all their axes, but neither which years make a decade nor what to call the file.

Neither CMIP7's tables nor its vocabulary say where a decade starts. CMIP6's document on file names has a rule for the name:
"Label with the years recorded in the first and last coordinate values", four digits each, the same for `yr` and `dec`. The
official CMIP7 checker reads the name the same way.

Decision:

- A decade starts in a year that ends in 0: 1850 to 1859, 1860 to 1869. mipwright cuts long outputs at the same years (ADR 40).
- The recipe makes the mean with `time_mean`, `time_max` or `time_min`, from any finer input. Each month counts by its days.
- The time is the middle of the decade, as for every other mean (ADR 23), and the file name has the year this middle is in. That is
  1855 for the decade from 1850. The decade from 1860 has a leap day more in its first half than in its second, so its middle is
  noon on 31 December 1864, and its name says 1864.
- A decade that isn't complete is refused, as a month that isn't complete is (ADR 17).

Rejected: 1855 and 1865 in the names, by rounding. The name would then differ from the time in the file.

Rejected: a shorter mean at the end of a run, for example of 2020 and 2021. It would stand beside means of ten years, with nothing in
the variable to tell them apart.

Rejected: leaving out an incomplete decade with a warning. Whoever asks for years that make no whole decade should hear it before
the run, not find it missing later. This can be added.

Consequences:

- mipwright can describe the eleven outputs, and no output of the data request lacks only a file name any more.
- The outputs every ten years need a run file of their own if the years of the others don't end with a decade. For a run
  from 1850 to 2021 that is `years: [1850, 2019]`.
- They read ten years of input for one value, so they take long on a large grid.

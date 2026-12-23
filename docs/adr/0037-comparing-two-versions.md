# 37. Two versions are compared file by file, without a tolerance

Status: accepted, 2026-12-23

Context: after a change to the code, `status` calls every file out of date, because other code made it. Whether
the change touched the data is another question, and only the files can answer it.

Decision: `mipwright compare OLD NEW` takes two records folders, `<root>/records/<version>`. A version has
exactly one, while its files are in a folder per output. No run file, model or recipe is needed, and the versions
can be in different output roots.

Files with the same name are compared: every value of every variable, and every attribute except `tracking_id`
and `creation_date`. A value that is missing in both files is equal. How a file is chunked and compressed is not
compared, because it doesn't change what a reader gets.

There is no tolerance. The report has the number of values that differ, the largest difference and its place, and
the means from the records. For a file that isn't the same, it lists what the records say was done differently.

A file is looked for below the root its records folder is in, not at the path in the record. In a copied root, that
path is the original's, and the copy would be the same as itself whatever happened to it.

Only `same` gives the exit code 0. Attributes count, because they are published too.

Rejected: a tolerance per variable; someone has to choose and maintain it, and a wrong one hides what was asked
for. Comparing the means in the records only: it is fast, but two fields with the same mean can differ everywhere.

Consequences: both files are read in full, chunk by chunk, so it takes minutes for long runs. The same output over
other years is in two lines, `only in old` and `only in new`; the years they share are not compared.

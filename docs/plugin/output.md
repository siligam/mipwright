# Before you write: look at the output

mipwright checks what the files say. Some mistakes are in what they don't say: a snapshot that looks like
a mean, or land that holds zeros. Units, axes and names are all right then, every check passes, and the
CMIP7 file is wrong.

So spend the first hour with the output, before you write any YAML. You need a few real files
(`ncdump -h` shows a header) and the settings the model ran with: its output namelist, or the
`file_def` for XIOS.

## What nothing will warn you about

| Look for | How to find out | If you miss it |
|---|---|---|
| **Snapshots that look like means.** Two sets of files can have the same variables and the same headers, one with means and one with snapshots. | The namelist says how each set was made. Look for a line that is commented out, too. If the model also writes the field summed up over time, its change over a month has to match the mean. | You declare a `time_method: mean` that isn't true, and mipwright believes you. |
| **Missing values stored as numbers.** Land in an ocean file may hold 0, with no `_FillValue`. | Look at the values at a place you know is land, or compare with the model's land-sea mask. | The zeros are written as data and pull every mean down. A [mask](model.md#a-mask-for-land-or-sea) takes them out. `run` [warns](../using/running.md#look-at-the-values) only if no value at all is missing on a global grid. |
| **A variable that isn't quite CMIP's.** Precipitation may leave out one kind of ice. Sea level may include the weight of floating ice. | Read CMIP's description with [`mipwright explain`](../using/new-recipe.md#1-read-what-cmip-asks-for), word by word, next to the model's documentation. Check a budget: over many years, precipitation and evaporation nearly balance. | The file has the right name and the wrong quantity. |
| **The direction of a flux.** One model can count some fluxes up and others down. | Compare the global mean with one whose sign you know. If the files have incoming, outgoing and net, see which way they add up. | The sign is wrong. The [table of values](../using/running.md#look-at-the-values) after a run shows it, if someone looks. |

Write what you find into `model.yaml`, with how you know it. A `time_method` or a `reason` that was copied
from another plugin looks the same as one that somebody checked.

## What mipwright catches, but you'll want to know early

These end in an error or a failed check, not in a wrong file. They decide how much work the
[reader](reader.md) is.

- **Where a mean is stamped.** In the middle of its month, or at the end? A field with a strong seasonal
  cycle [tells you](reader.md#time-where-the-stamp-sits).
- **Which file holds which month.** With stamps at the end, December may be in the next year's file
  ([finding a year's files](reader.md#finding-a-years-files)).
- **Degrees or radians**, and whether the cells' corners are in the files.
- **Dimensions of length one**, such as the height of a 2 m temperature. The reader drops them.
- **Units that aren't CF**: brackets, `C` for degrees Celsius, `Kg`, or none at all
  ([units](model.md#facts-found-the-hard-way)).
- **The grid's CMIP7 label.** `mipwright grids --cells` finds it. If there is none, ask for one now,
  because registering takes time.

## Compare with the model's own numbers

Many models write global means of their main fields for monitoring. Compute the same mean from the files you
want to use. If the two agree, you have the right files, the right months and the right sign. It is the
cheapest check there is.

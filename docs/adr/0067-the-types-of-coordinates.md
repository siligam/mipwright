# 67. Coordinates are checked against the table's data type

Status: accepted, 2026-12-28

Context: CMIP7's coordinate table gives most axes a data type: `double` for numbers, `character` for text. Each axis
kind makes its own coordinate and writes float64, whatever the model's file has. The checks looked at the type of the
output's variable, but not at the types of its coordinates. A kind that wrote float32, from a plugin for example, would
have gone unnoticed.

Decision: a new check, `coordinates.type`, compares every coordinate, its bounds and the terms of its formula with the
type in the table. It belongs to finishing, not to the kinds, so a new kind is covered without doing anything. It runs in
memory and again on the written file. Where the table gives no type, as for hybrid levels, float64 is expected.

Rejected:

- Setting the type from the table when the file is written. A float32 0.45 becomes 0.44999998807907104, and nobody
  hears of it. The kind has to make the number, because it knows what was meant.
- An option to keep the model's type. The table leaves no choice.
- A check in each kind. The next kind could forget it.

Consequences: no file changes. The index of the cells (`i`) isn't in the table and isn't checked.

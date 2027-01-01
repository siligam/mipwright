# Concepts

The other pages say what to do. These say why it works that way: one idea per page, each with a
picture and an example from AWI-ESM3. You don't need them to write a recipe, but they help when
mipwright does something you didn't expect.

They follow the data, from the model's files to the CMIP7 file:

| If you wonder… | read |
|---|---|
| why a recipe can't see what CMIP asks for | [Layers](layers.md) |
| how one core reads every model's output | [The canonical form](canonical-form.md) |
| where units come from, and when mipwright only assumes them | [Units](units.md) |
| why a variable is not the same thing as a set of files | [Streams and variables](streams.md) |
| why a snapshot never becomes a mean | [Time methods](time-methods.md) |
| who writes the bounds and the coordinate attributes | [Axis kinds and finishing](axis-kinds.md) |
| how the overturning is made, the output with the most steps | [The overturning, with small numbers](overturning.md) |

One thought is behind all of them: **say each fact once, where it is known, and refuse rather than
guess**. Where refusing would stop too many good runs, mipwright assumes, and writes the
assumption into the run record.

# 81. An output of numbers with a meaning

Status: accepted, 2026-12-30.

Context: the values of `basin` are not amounts. Each number stands for an ocean: 2 is the Atlantic, 3 the Pacific. CMIP7's table gives
it the type `integer`, and says what each number means in `flag_values` and `flag_meanings`, the two attributes CF has for this. Until
now every output was written as float32, and these entries of the table were not read.

Decision: the spec says whether the table wants whole numbers, and what each of them means. Then

- the variable is written as int32, with the table's own fill value for integers (-999);
- `flag_values` and `flag_meanings` are written as the table has them, all of them, also those the model doesn't use. The checks look
  at them in the finished file as at every other attribute;
- a recipe has to give whole numbers. Decimal ones are refused and not rounded: between 2 and 3 there is no ocean.

Which number a place in the model gets is the model's business. AWI-ESM3's mesh has a mask with numbers of its own and their names;
the grid provider turns them into CMIP's by the names, and refuses a name that CMIP doesn't have.

Rejected:

- Writing float32 as for all others. The table says `integer`, and the attributes have to be of the variable's type.
- A setting in the model description. The table already says it.
- Leaving out the flags that aren't used. Then the same number could seem to mean something else in another model's file.

Consequences: of the outputs mipwright can describe, this is only `basin`. `mipwright versions install` checks that new tables have the
fill value for integers too.

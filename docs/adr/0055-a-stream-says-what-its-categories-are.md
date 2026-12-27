# 55. A stream says what its categories are

Status: accepted, 2026-12-27

Context: the reader gives each category by CMIP's name ([ADR 54](0054-categories-go-by-name.md)), but the files have the
model's own. LPJ-GUESS writes four columns, `psl crp pst urb`. Somebody has to say that `pst` means pastures. In the code
of a reader, people who know the model but don't read Python wouldn't see it. It is also the one place where crops and
pastures could be exchanged without any check noticing.

Decision: a stream in the model description may have `categories`, a mapping of the model's name for each category to
CMIP's:

```yaml
categories: {psl: primary_and_secondary_land, crp: crops, pst: pastures, urb: urban}
```

- It belongs to the stream, because it says how a set of files is laid out. The same quantity can be in another stream
  without categories.
- The reader gets it with each variable (`ModelVariable.categories`), finds the values by the model's names, and gives
  CMIP's in the canonical `category`.
- After reading, a run compares the names in the data with those in the description, in any order. A reader that ignores
  the key is found there, and by the conformance kit (`model_facts`).
- A name of CMIP's can be there only once. Two of the model's types that are one for CMIP would have to be added up by their
  areas, and no reader does that yet.
- Whether CMIP knows a name is not checked when the description is loaded, because that depends on the output. The axis kind
  checks it.

Rejected: the key on each variable. The four outputs of LPJ-GUESS would repeat it, and one of them could differ.

Rejected: a reader that knows the names itself. It stays possible, for files that already have CMIP's names: a stream without
`categories` is not checked.

Consequences:

- Descriptions without the key don't change.
- LPJ-GUESS writes 0 where a type has no area, and the outputs keep it. The model description says so in a comment.

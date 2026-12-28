# 65. A name that is there twice is refused

Status: accepted, 2026-12-28

Context: recipes, the model description and the run file are YAML, with names on the left. YAML forbids the same name
twice in one mapping, but PyYAML keeps the last one and says nothing. A second recipe for an output, or a variable
described again further down a long file, replaced the first. The files were written, and nothing said which was used.

Decision: all three files are read by one small module, `yamltext.py`, which finds such names at every depth. Each is
a problem with its lines, listed with the other problems of the file, and the file is refused.

- A key that replaces one taken in with `<<` is fine. That is what `<<` is for.
- `mipwright versions update` refuses such a run file too, as it couldn't tell which one to change.

Rejected:

- A warning. One of the two is a mistake, and mipwright can't know which.
- Accepting two that say the same. The next change would go into only one of them.
- Another YAML library that refuses it by itself. It would be one more dependency for one check.

Consequences: a file that loaded before can be refused now. Data that comes as a Python mapping
(`ModelDescription.from_mapping`) can't be checked, since the first one is gone by then.

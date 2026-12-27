# 61. What one MIP era decides is in its profile

Status: proposed, 2026-12-28

Context: mipwright writes CMIP7, and what is special to CMIP7 is spread over the core. The branded name is split in
eight modules. The tables and the vocabulary are read in `spec/`, the attributes and the paths are made in `write.py`.
CMIP6 had other names, tables, paths and attributes, and CMIP8 will have its own. Then CMIP7 would have to be replaced,
or many places would need to ask which era it is.

Models, readers, units and time methods don't depend on the era, and most kinds of axes don't either.

Decision:

- One object, the MIP profile (`MipProfile` in `mip.py`), answers all questions about the era: what an output's name
  says, what its table asks for, which identities and grid labels are registered, the global attributes, the path, and
  which versions of the tables and the vocabulary there are.
- CMIP7 is the package `mips/cmip7/` in mipwright, with its tables and its vocabulary.
- The core asks the profile in use, `mip.active()`. It never imports from `mips/`, and `tests/test_layers.py` checks that.
- The profile is found through an entry point, as everything that can be exchanged (ADR 5). `cmip.era` in the run file
  names it, and the default is `cmip7`. A process uses one era, as it uses one version of the tables (ADR 24).
- The run record says which era it was.
- The interface isn't settled. Only CMIP7 uses it, and with one era it would be guessed wrong. It can change in any
  version until there is a second one.

Rejected:

- Waiting for CMIP8. Every new feature would add to what has to be taken apart then.
- A package of its own for CMIP7. mipwright can't write anything without an era, and each change of the interface would
  need two releases that fit together.
- A branch on the era where it matters. It is the same as for models: each era would add to every place.

Consequences:

- The files don't change.
- Code that imported `mipwright.spec.tables`, `mipwright.spec.vocab` or `Identity` from `mipwright.write` has to look in
  `mipwright.mips.cmip7` and `mipwright.mip`.
- Still CMIP7's in the core: the list of regions in `region.py`, the file names that `crosscheck` reads, and the grid
  label in the model description, which is one for all eras. They wait for a second era.

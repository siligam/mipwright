# 32. The run record says which code made the file

Status: accepted, 2026-12-23

Context: the record named mipwright's version and nothing about the model plugin. Versions change with a
release, code changes in between: a corrected reader leaves every version as it was. Old and new files
could be in one folder with nothing to tell them apart.

Decision: the record has

- `code`: for mipwright and each package whose plugin this output uses (model, reader, grid, operations,
  axis kinds), the version, a hash of all its Python files, and the git commit if the package is in a
  repository, with `+changes` if its Python files differ from it;
- `model_facts`: a hash of what the model description says about this output's inputs and their grid.

They are apart because they reach differently far. New reader code can change every output of a model, a
corrected unit only those that read the variable. `recipes.yaml` is in neither: the record has the recipe.

Rejected: only the commit. Clusters often have no git on their compute nodes, and people run code they
haven't committed. A hash of every file in the package: correcting one recipe would put all outputs in
question. The versions of numpy, xarray and the others: they change often and rarely matter; the lock
file has them.

Consequences: a comment in a Python file changes the hash. That can't be told from a real change, and
the hash doesn't claim to.

# 77. A note after CMIP's description

Status: accepted, 2026-12-29.

Context: the `comment` in each file is the data request's description of the output. Sometimes a user of the file needs to know more.
The melting of the snow on sea ice (`snm`) has the standard name of a melt flux, which suggests that melting is positive. Its description
says "always negative or zero". Both are CMIP's. Whoever opens the file sees the name and a negative number and may take it for a
mistake. So far the explanation is in a comment in `recipes.yaml`, which no user of the file sees.

Decision: the model description can have a note for an output.

```yaml
notes:
  seaIce.snm.tavg-u-hxy-si.mon.glb:
    text: Melting is negative here, as the description says, although the standard name is that of a melt flux.
    reason: The description comes from Notz et al. (2016), appendix E
```

- **After CMIP's text.** The file's `comment` is the description, then `Note: ` and the text. The description is never changed or left out.
  The official checker asks that the `comment` contains it. An output without a description has only the note.
- **A text and a reason, both needed.** The text is for people who use the file. The reason says how one knows it. Both are in
  the run record.
- **By the output's name in the recipes,** with its `@grid` if it has one. `check_model` reports a note for an output without a recipe.
- **A changed note makes the file out of date,** for `status` and `run --missing`, because the file would say something else.
- **Shown** by `explain`, `diagnose` and `definition_review`.

A note explains. It doesn't allow anything: units, standard name and all other attributes come from the table as before, and no
check is skipped.

When the data request seems wrong, first look for where its text comes from, and ask people who know the model. If it is still
open, follow the request, because users compare models by it. Then write a note, and tell the people who maintain the request.

Rejected:

- Replacing the description. The official checker reports it, and the user of the file no longer sees what was asked for.
- A note in the run file. It belongs to the model and its recipe, not to one run.
- A note in `recipes.yaml`. A recipe is one expression, and many functions take the name and the expression.
- Showing it after each `run`. It says the same every time, and a warning there should be something to act on.

Consequences:

- `ds.mip.view` knows no model, so what it returns has no note. Only `run` writes files.
- Nothing checks that the values agree with the note, or with a sign that the description states.

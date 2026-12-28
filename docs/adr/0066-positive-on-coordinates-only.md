# 66. `positive` is written on coordinates only

Status: accepted, 2026-12-28

Context: CMIP7's tables give 176 of their 1198 entries a direction, `positive: up` or `down`: heat fluxes, radiation,
stress and others. mipwright copied it into the file, as an attribute of the output's variable. CF has `positive` for
something else: the direction in which a vertical coordinate increases. Its Appendix A lists it for coordinate and
boundary variables, not for data variables. CMOR takes the direction in the table as an instruction, to decide whether
the values need the other sign. It writes the attribute only where the table lists it as required, and no CMIP7 entry
does.

Decision: the output's variable gets no `positive`. The direction stays in `VariableSpec.positive`, and `explain`, the
values that `run` prints and `sign_review` show it, because a wrong sign has to be found before the file is written.
Depth, height and model levels keep their `positive`, as CF asks.

Rejected:

- Keeping it because it does no harm. The checkers accept it, but a program that looks for the vertical coordinate by
  this attribute can take the variable for one.
- An option in the run file. Two files of the same output would differ for no reason in the data.

Consequences: the values don't change. Files from earlier versions have the attribute, and there is no need to write
them again for this. Who reads a file finds the direction in the standard name, such as `toa_outgoing_shortwave_flux`,
or in CMIP's table.

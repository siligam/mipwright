# Vendored CMIP7 CMOR tables

From [WCRP-CMIP/cmip7-cmor-tables](https://github.com/WCRP-CMIP/cmip7-cmor-tables), tag
`DR-1.2.2.6-v1.0.1` (data request content v1.2.2.6, tables dated 2026-11-19), BSD-3-Clause
(`LICENSE`). Files copied unchanged from `tables/`:

- `CMIP7_aerosol.json`: `fb617f79c9ef5047b9629ec597026a50089124b38c515f6f75b20477078001db`
- `CMIP7_atmos.json`: `b896c2db8a8f320b0e3bae22d8687973d9cbd7d77ecffdce77d40e98cd9a8a2d`
- `CMIP7_atmosChem.json`: `98ddfc775b5b36740d811874e220c7657c16e848e2758e8d2a33961d3682ab3f`
- `CMIP7_land.json`: `6aadcb035a57890bc86ae8bf42628f8ba2cebe63db0dd41f62b7f85dfe1d112a`
- `CMIP7_landIce.json`: `ee5a02330f13c38027db4c9e83e02e749c497e752e94ee4591a472a0b887a001`
- `CMIP7_ocnBgchem.json`: `beb6c119d142491d9c1e27704f677f2cc688aab66ea6f22969797486fb485bc2`
- `CMIP7_ocean.json`: `eff196e8a2aa2f1551fb1b9eb544f0c81942cd85ab571055261e3a96026dfa89`
- `CMIP7_seaIce.json`: `7bfd2531a33a47c0bf0155c1597db1b361c569ddbed450d53253b9c88cdf66eb`
- `CMIP7_coordinate.json`: `04c2eb9e421821f415ff2bb63a18eb0476e4a02c905669f0f008d62e28fbdb12`
- `CMIP7_formula_terms.json`: `ff0d69fa355bc76ef68793767d0d7f1ba27853d3e8ccfb0db956aca21fdd2094`
- `LICENSE`: `2fb09b30c2ac4171e697ffbbb7009f86c4237345fd0d63b1daded9d38c32c0eb`

These are all realms of the release. The checksums are also in `tests/test_spec.py`. To move to a
new tag, replace all files together and update `TAG` in `mips/cmip7/tables.py`.

A run file can name another release (`cmip.tables`, ADR 0024). `mipwright versions install <tag>`
puts it next to the vocabularies, not here.

## Descriptions from the data request

The tables above leave every variable's `comment` empty on purpose: comments differ between
outputs that share a branded name, and upstream recommends a separate file keyed by the CMIP7
compound name ([cmip7-cmor-tables#16](https://github.com/WCRP-CMIP/cmip7-cmor-tables/issues/16)).
Such a file, `dreq_descriptions.json`, can be made from the `Description` of every output in
[CMIP7_DReq_Content](https://github.com/CMIP-Data-Request/CMIP7_DReq_Content)
(`airtable_export/dreq_release_export.json`).

It is not in this folder, because that repository states no licence. `mipwright versions install`
downloads the data request tag `v1.2.2.6` from its source and makes the file on your machine. Only
whitespace and the Markdown escapes `\_` and `\*` are stripped. The result must have the checksum
`DESCRIPTIONS_SHA256` in `mips/cmip7/tables.py`. When you change `TAG`, run the command: its error names
the new checksum.

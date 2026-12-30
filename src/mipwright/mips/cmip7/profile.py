"""CMIP7: branded names, its CMOR tables and vocabulary, its file names and attributes."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

from mipwright.errors import MipwrightError
from mipwright.mip import VARIANT, GridIdentity, Identity, read_identity
from mipwright.mips.cmip7 import tables, versions, vocab
from mipwright.spec import OutputName, VariableSpec

MIP_ERA = "CMIP7"
EXTREMES_OF_MEANS = {
    # Its long name is "Maximum Hourly Precipitation Rate", and the data request describes the daily
    # one as "Daily Maximum Hourly Precipitation Rate".
    "pr_tmax-u-hxy-u": "1h",
}
"""The table entries that are a maximum of means, and how long each mean is. Their ``cell_methods``
say only ``time: maximum`` (ADR 0057)."""
ONE_CELL = {
    "glb": "g010",
    "nh": "g011",
    "sh": "g012",
    "30S-90S": "g015",
    "grl": "g016",
    "ata": "g017",
}
"""The grids with one cell, by region: the official checker asks for these (ADR 0050)."""
BASIN_BY_LATITUDE = "g262"
"""The grid of what is given for each basin and latitude (``hyb``): the official checker asks for
its type (ADR 0086)."""


def _parts(branded: str) -> dict[str, str]:
    """The pieces of a branded name:
    ``realm.variable.temporal-vertical-horizontal-area.frequency.region``. The only place that
    takes one apart."""
    pieces = branded.split(".")
    if len(pieces) != 5:
        raise MipwrightError(
            "spec", f"{branded!r}: a branded name is realm.variable.branding.frequency.region"
        )
    realm, variable, branding, frequency, region = pieces
    labels = dict(
        zip(("temporal", "vertical", "horizontal", "area"), branding.split("-"), strict=False)
    )
    return {
        "realm": realm,
        "variable": variable,
        "branding": branding,
        "frequency": frequency,
        "region": region,
        **labels,
    }


class Cmip7:
    """The profile (``mipwright.mip.MipProfile``)."""

    era = "cmip7"
    vocabulary = vocab
    tables = tables
    tracking_prefix = "hdl:21.14107/"

    def parse(self, output: str) -> OutputName:
        """``realm.variable.branding.frequency.region``.

        >>> PROFILE.parse("seaIce.siarea.tavg-u-hm-u.mon.nh").one_number
        True
        """
        parts = _parts(output)
        return OutputName(
            text=output,
            variable=parts["variable"],
            frequency=parts["frequency"],
            group=parts["realm"],
            region=parts["region"],
            one_number=parts.get("horizontal") == "hm",
        )

    def entry(self, name: OutputName) -> Mapping[str, Any]:
        """The table entry, with what the tables leave out: ``comment`` from the data request,
        ``cell_measures`` from the vocabulary."""
        key = f"{name.variable}_{_parts(name.text)['branding']}"
        found = tables.variable_entry(name.group, key)
        return MappingProxyType(
            {
                **found,
                "comment": found["comment"] or tables.description(name.text),
                "cell_measures": found["cell_measures"] or vocab.cell_measures(key),
                "modeling_realm": found["modeling_realm"] or name.group,
                "missing_value": tables.header(name.group).get("missing_value"),
                "int_missing_value": tables.header(name.group).get("int_missing_value"),
                "extreme_of_means": EXTREMES_OF_MEANS.get(key),
            }
        )

    def described(self, name: OutputName) -> tuple[str, ...]:
        """The outputs with the same variable and branding that the data request describes."""
        return tables.described(name.text.rsplit(".", 2)[0])

    def identity(self, data: Mapping[str, Any]) -> Identity:
        """The run file's ``identity``, checked against the vocabulary."""
        return read_identity(data, vocab, MIP_ERA)

    def cells(self, label: str) -> int | None:
        """How many cells the grid label is registered with (ADR 0049)."""
        return vocab.cells(label)

    def grids(self, cells: int | None = None) -> list[tuple[str, int | None, str, str]]:
        """The registered grids, or those with that many cells."""
        return vocab.grids(cells)

    def output_label(self, output: str, label: str) -> str:
        """The grid label of an output made on the grid ``label``: the same, unless the output has
        other cells. One number for its region (``hm``) has a label of its own (ADR 0050), and so
        has a value for each basin and latitude (``hyb``, ADR 0086).

        >>> PROFILE.output_label("ocean.hfbasin.tavg-u-hyb-sea.mon.glb", "g238")
        'g262'
        """
        parts = _parts(output)
        if parts.get("horizontal") == "hyb":
            return BASIN_BY_LATITUDE
        return ONE_CELL.get(parts["region"], label) if parts.get("horizontal") == "hm" else label

    def global_attributes(
        self,
        spec: VariableSpec,
        identity: Identity,
        grid: GridIdentity,
        *,
        tracking_id: str,
        creation_date: datetime,
    ) -> dict[str, str | float]:
        """The global attributes of one output file."""
        parts = _parts(spec.name)
        match = VARIANT.fullmatch(identity.variant_label)
        assert match is not None  # Identity checked it
        r, i, p, f = match.groups()
        header = tables.header(parts["realm"])
        attrs: dict[str, str | float] = {
            "Conventions": header["Conventions"],
            "activity_id": identity.activity_id,
            "area_label": parts["area"],
            "branded_variable": f"{spec.out_name}_{parts['branding']}",
            "branding_suffix": parts["branding"],
            "creation_date": creation_date.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "data_specs_version": vocab.single("data_specs_version"),
            "drs_specs": vocab.single("drs_specs"),
            "experiment_id": identity.experiment_id,
            "forcing_index": f,
            "frequency": spec.frequency,
            "grid_label": grid.label,
            "horizontal_label": parts["horizontal"],
            "initialization_index": i,
            "institution_id": identity.institution_id,
            "license_id": identity.license_id,
            "mip_era": MIP_ERA,
            "nominal_resolution": grid.nominal_resolution,
            "physics_index": p,
            "product": header["product"],
            "realization_index": r,
            "realm": spec.realm or parts["realm"],
            "region": parts["region"],
            "source_id": identity.source_id,
            "temporal_label": parts["temporal"],
            "tracking_id": tracking_id,
            "variable_id": spec.out_name,
            "variant_label": identity.variant_label,
            "vertical_label": parts["vertical"],
        }
        if identity.parent is not None:
            p_ = identity.parent
            attrs |= {
                "branch_time_in_child": p_.branch_time_in_child,
                "branch_time_in_parent": p_.branch_time_in_parent,
                "parent_activity_id": p_.activity_id,
                "parent_experiment_id": p_.experiment_id,
                "parent_mip_era": p_.mip_era,
                "parent_source_id": p_.source_id,
                "parent_time_units": p_.time_units,
                "parent_variant_label": p_.variant_label,
            }
        if grid.description:
            attrs["grid"] = grid.description
        if spec.cell_measures:
            # CF: variables named in cell_measures that are not in this file (areacella is
            # published once per grid, not with every variable).
            attrs["external_variables"] = " ".join(spec.cell_measures.split()[1::2])
        return attrs

    def path(
        self,
        spec: VariableSpec,
        identity: Identity,
        grid: GridIdentity,
        *,
        time_range: str | None,
        version: str,
    ) -> Path:
        """Directory and file name by the CMIP7 DRS; ``version`` like ``v20261220``."""
        parts = _parts(spec.name)
        mapping = {
            "drs_specs": vocab.single("drs_specs"),
            "mip_era": MIP_ERA,
            "activity": identity.activity_id,
            "institution": identity.institution_id,
            "source": identity.source_id,
            "experiment": identity.experiment_id,
            "variant_label": identity.variant_label,
            "region": parts["region"],
            "frequency": spec.frequency,
            "variable": spec.out_name,
            "branding_suffix": parts["branding"],
            "grid_label": grid.label,
            "directory_date": version,
        }
        directory = vocab.drs("directory", mapping)
        name = vocab.drs("file_name", mapping | ({"time_range": time_range} if time_range else {}))
        return Path(directory) / name

    def attribute_problems(self, attrs: Mapping[str, Any]) -> list[str]:
        """esgvoc's verdict on the global attributes."""
        return vocab.attribute_problems(attrs)

    def choose(self, versions: Mapping[str, Any]) -> list[str]:
        """``tables`` and ``vocabulary``, exactly those or the tested ones (ADR 0024)."""
        known = ("tables", "vocabulary")
        problems = [
            f"cmip.{k}: unknown key (known: era, {', '.join(known)})"
            for k in sorted(map(str, versions))
            if k not in known
        ]
        chosen: list[tuple[Any, str]] = []
        for key, source, default, fixed in (
            ("tables", tables, tables.TAG, tables.FIXED_TAG),
            ("vocabulary", vocab, vocab.DB_VERSION, vocab.FIXED_VERSION),
        ):
            version = versions.get(key, default)
            if not isinstance(version, str) or not fixed.fullmatch(version):
                problems.append(
                    f"cmip.{key}: {version!r} is not a fixed version like {default}; mipwright "
                    "versions update writes the newest versions' numbers into the run file"
                )
                continue
            try:
                source.find(version)
            except MipwrightError as err:
                problems.append(f"cmip.{key}: {err.message}")
            chosen.append((source, version))
        if not problems:
            for source, version in chosen:
                source.use(version)
        return problems

    def chosen(self) -> dict[str, str]:
        """The versions in use, as a run file names them."""
        return {"tables": tables.version(), "vocabulary": vocab.versions()["vocabulary"]}

    def versions(self) -> dict[str, str]:
        """The tables' tag, the vocabulary's version and its universe's."""
        return {"tables": tables.version(), **vocab.versions()}

    def tested(self) -> dict[str, str]:
        """Those this mipwright was tested with."""
        return {
            "tables": tables.TAG,
            "vocabulary": vocab.DB_VERSION,
            "universe": vocab.UNIVERSE_VERSION,
        }

    def listing(self) -> str:
        """The tables and vocabularies there are."""
        return versions.listing()

    def install(self, version: str | None, progress: Callable[[str], None]) -> str:
        """Install tables or a vocabulary; without a version, the tested ones."""
        return versions.install(version, progress)

    def newest(self) -> dict[str, str]:
        """The newest tables and vocabulary (network)."""
        return versions.newest()


PROFILE = Cmip7()

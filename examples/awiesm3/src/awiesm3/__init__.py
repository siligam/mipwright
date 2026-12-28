"""AWI-ESM3 as a mipwright model package: ``model.yaml`` (what the model writes), ``recipes.yaml``
(how each CMIP7 output is computed) and ``reader.py`` (XIOS files to canonical form).

>>> model().resolve("tsr", "mon").accumulated
'1h'
>>> recipes()["atmos.rtmt.tavg-u-hxy-u.mon.glb"]
'rsdt - rsut - rlut'
"""

from importlib.resources import files

from mipwright import yamltext
from mipwright.errors import MipwrightError
from mipwright.model import ModelDescription

_HERE = files(__name__)


def model() -> ModelDescription:
    """The model description, registered as ``awiesm3-lr`` under ``mipwright.models``."""
    return ModelDescription.from_yaml(_HERE.joinpath("model.yaml"))


def recipes() -> dict[str, str]:
    """Recipes by CMIP7 branded name; a name that is there twice is refused, as in a run."""
    text = _HERE.joinpath("recipes.yaml").read_text(encoding="utf-8")
    recipes, repeated = yamltext.parse(text)
    if repeated:
        raise MipwrightError("recipe", "recipes.yaml: names that are there twice", tuple(repeated))
    return recipes

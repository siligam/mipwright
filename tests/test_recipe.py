import pytest

from mipwright.errors import MipwrightError
from mipwright.recipe import Operation, parse
from mipwright.recipe.operations import BUILTIN

OPS = {"deaccumulate": None, "integrate": None, "time_mean": None}
REcoM = {"phyn", "phyd", "phyc_cocco", "pp", "chl"}


def test_direct_variable():
    assert parse("chl", REcoM, OPS).inputs == ("chl",)


def test_backticks_for_names_that_are_not_identifiers():
    r = parse("deaccumulate(`ttr`) - `2t` * 0", {"ttr", "2t"}, OPS)
    assert r.inputs == ("2t", "ttr")
    assert r.operations == ("deaccumulate",)


def test_unknown_names_and_syntax_reported_together():
    with pytest.raises(MipwrightError) as err:
        parse("phyn + phyx + chl ** 2 + integrate(pp, how=mean)", REcoM, OPS)
    assert err.value.layer == "recipe"
    assert err.value.problems == (
        "no input 'phyx'; did you mean 'phyn'?",
        "not allowed in a recipe: 'chl ** 2'",
        "integrate(how=...): keyword values must be numbers or text",
    )


def test_true_and_none_are_no_numbers():
    with pytest.raises(MipwrightError) as err:
        parse("phyn + True + integrate(phyn, how=None)", REcoM, OPS)
    assert err.value.problems == (
        "not allowed in a recipe: 'True'",
        "integrate(how=...): keyword values must be numbers or text",
    )


def test_not_an_expression():
    with pytest.raises(MipwrightError, match=r"not an expression"):
        parse("chl = 1", REcoM, OPS)


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("rm -rf", "no input 'rm'"),
        ("rm -rf /", "not an expression"),
        ("$(rm -rf x)", "not an expression"),
        ("`rm -rf /`", "no input 'rm -rf /'"),
        ("__import__('os').system('true')", "not allowed in a recipe"),
        ("eval('1')", "no operation 'eval'"),
        ("chl.__class__", "not allowed in a recipe"),
        ("(lambda: chl)()", "not allowed in a recipe"),
        ("[chl for chl in pp]", "not allowed in a recipe"),
    ],
)
def test_a_recipe_runs_no_code(text, problem):
    """A recipe is arithmetic on the model's variables; no shell or Python gets its text."""
    with pytest.raises(MipwrightError) as err:
        parse(text, REcoM, BUILTIN)
    assert err.value.layer == "recipe"
    assert problem in str(err.value)


def test_same_problem_once():
    with pytest.raises(MipwrightError) as err:
        parse("x + x", REcoM, OPS)
    assert len(err.value.problems) == 1


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("time_mean(chl, pp)", "time_mean: takes 1 input, got 2"),
        ("above_surface(chl)", "above_surface: takes 2 inputs, got 1"),
        ("deaccumulate(pp, chl)", "deaccumulate: takes 1 input, got 2"),
        ("deaccumulate(pp, perod='1h')", "deaccumulate: no 'perod'; did you mean 'period'?"),
        ("surface_layer(chl, level=1)", "surface_layer: no 'level'; it has no options"),
        ("time_mean(chl, periods=3)", "time_mean: no 'periods'; it has no options"),
    ],
)
def test_a_call_the_operation_cant_take(text, problem):
    """It was a TypeError from inside the evaluation."""
    with pytest.raises(MipwrightError) as err:
        parse(text, REcoM, BUILTIN)
    assert err.value.problems == (problem,)


def test_a_plugins_operation_may_take_any_number_of_inputs():
    def total(*fields, weight=1.0):
        return sum(fields) * weight

    ops = {"total": Operation("total", total, lambda *u, **k: u[0], "sum")}
    assert parse("total(phyn, phyd, pp, weight=2)", REcoM, ops).inputs == ("phyd", "phyn", "pp")

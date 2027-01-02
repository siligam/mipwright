# mipwright

**CMORization where a model plugs in as data, and every output is checked against what CMIP asks
for.**

<figure class="mw-figure">
--8<-- "i1-hero.svg"
<figcaption>Model files go in as the model wrote them. Four parts, each owned by the person who
knows it, meet in a fixed sequence of stages. CMIP7 files come out, each with a record of how it
was made.</figcaption>
</figure>

You bring a model's output and one line of science for each output you want. mipwright gives you
back CMIP7 files that pass the official checker, and a record of how each one was made. You don't
write a pipeline, and you don't write variable names, bounds or attributes by hand: they follow
from the CMIP tables.

## Where to start

To see it work first, take the [quick start](quickstart.md): a few commands, no model needed.

<div class="grid cards" markdown>

-   **I have a model run and need CMIP7 files**

    ---

    Start with [why mipwright works the way it does](why.md) and
    [the journey of one output](journey.md), and [explore the others](explore.md). Then [Using mipwright](using/index.md) covers the
    run file, recipes, the diagnose report and what to do when mipwright says no.

-   **I want to add my model**

    ---

    A model is a small Python package, mostly YAML. [Adding your model](plugin/index.md)
    walks through one, step by step, with a kit that tells you what is missing.

-   **I want to work on mipwright itself**

    ---

    The [concepts](concepts/index.md) explain the ideas, one page each.
    [Working on mipwright](development/index.md) has the rules, the tests and how to add an
    operation or an axis kind.

</div>

!!! note "Status: an early version"

    Names and file formats can still change. The
    [changelog](https://github.com/siligam/mipwright/blob/main/CHANGELOG.md) says when they do.

    This site describes the newest state of mipwright, which can be a little ahead of the latest
    release. What isn't released yet is in the changelog under "Unreleased".

    The example model is AWI-ESM3 (OpenIFS and its wave model through XIOS, FESOM2 with REcoM, LPJ-GUESS), and
    the core has not a single line of code about it. On output written from its real model data, the
    official CMIP7 checker has nothing to report, apart from two
    known findings on outputs for a latitude band ([ADR 0021](adr/0021-regions.md) explains
    them). [Status](status.md) says what works and what is missing.

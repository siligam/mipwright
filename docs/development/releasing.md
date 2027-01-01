# Making a release

A release is a tag on `main` and a page on GitHub with the wheel. mipwright isn't on PyPI.

## When

A merge to `main` is no reason for a release. Every new number makes the files people already have out of date
for `status` and `run --missing`, even if the code that wrote them is the same. Good reasons are:

- a mistake that can give a wrong file is fixed: release soon;
- someone needs something that is only on `main`;
- something has to name a fixed version, such as a production run or a talk.

Otherwise let the changes collect. Don't release for a change to the documentation only.

## Which number

While the version starts with 0, a new minor version (0.1 to 0.2) may ask people to change their run
file, recipes or plugin. A new patch version (0.1.0 to 0.1.1) must not.

## Review the core first

The tests only find what someone thought of. So before a release, have the changes to the core reviewed once more, by a
person or a tool that hasn't written them, if since the last review

- a pull request changed what all outputs go through: the stages, time, units, writing, or a rule with a
  [decision record](index.md#when-to-write-a-decision-record);
- or about 500 lines have changed in `src/mipwright`: `git diff --shortstat <last reviewed commit> -- src/mipwright`.

Review each pull request of the first kind by itself, and smaller changes together. New recipes alone don't need it:
their values are compared with the model's own files.

Reproduce a finding before you fix it, and give each fix a test. What can give a wrong file without an error is fixed
before the release. The rest can wait, if it is written down.

## Before

In a pull request:

1. Set `version` in `pyproject.toml` and in `examples/awiesm3/pyproject.toml`, and run `uv lock`. The run
   records name both.
2. In `CHANGELOG.md`, give the version its date. Say what people have to change, not only what is new.
3. Put the new tag into the install commands in [Using mipwright](../using/index.md#install-it) and
   [Following a run](../using/following.md#watch-a-run), the `pyproject.toml` in
   [step 1 of the plugin guide](../plugin/package.md#the-pyprojecttoml) and the example in
   [When mipwright changes](../plugin/versions.md#moving-to-a-new-version). Search `docs/` and `README.md`
   for the old number, and for notes that something isn't released yet.
4. Read the overview pages and look at the pictures, next to the changelog
   ([the list](docs.md#before-a-release)). The tests can't see an outdated sentence.

The checks on the pull request also build the wheels, install them into an empty environment and run the
[quick start](../quickstart.md) with them. That finds a file that is missing from the package, which the
other tests can't.

## The release

After the merge, on an up-to-date `main` whose checks are green:

```sh
git tag -a v0.1.0 -m "mipwright 0.1.0"
git push origin v0.1.0
rm -rf dist
uv build --wheel
gh release create v0.1.0 dist/mipwright-0.1.0-py3-none-any.whl --verify-tag --title "mipwright 0.1.0" --notes-file notes.md
```

`notes.md` is that version's part of `CHANGELOG.md`. Then try the install commands in an empty folder.

Never move a tag that is pushed: run records name the version. If something is wrong, make the next one.

# Decisions

Each record says what was decided, what was turned down and why. They are kept as they were
accepted, so an early one may describe something a later one extends.

They are sorted by what they are about, and by number within a topic.

## Structure

| Record | Decision |
|---|---|
| [1](../adr/0001-layers.md) | Four layers, and imports go one way |
| [2](../adr/0002-canonical-form.md) | Readers return one canonical form, and nothing after them sees a model's names |
| [3](../adr/0003-finishing-from-the-spec.md) | Finishing follows from the spec, and users don't list its steps |
| [5](../adr/0005-entry-points.md) | Every extension is an entry point, the built-in ones too |
| [7](../adr/0007-kinds-claim-table-axes.md) | The spec is compiled from the CMIP7 tables, and kinds claim its axes |
| [9](../adr/0009-support-variables-and-coordinates.md) | Bounds and corners travel with the data |
| [12](../adr/0012-diagnose-runs-the-same-stages.md) | `diagnose` runs the same stages as `run` |
| [13](../adr/0013-conformance-kit.md) | A conformance kit says what every model plugin must do |
| [24](../adr/0024-choosing-table-and-vocabulary-versions.md) | A run file can choose the versions of the tables and the vocabulary |
| [61](../adr/0061-the-mip-profile.md) | What one MIP era decides, such as names and paths, is in its profile |

## Describing a model

| Record | Decision |
|---|---|
| [11](../adr/0011-grid-fields-for-fixed-fields.md) | Fixed fields come from the grid |
| [16](../adr/0016-what-a-missing-value-means.md) | What a missing value means is a model fact, with its reason |
| [19](../adr/0019-name-in-the-files.md) | A variable can have another name in the files |
| [20](../adr/0020-streams.md) | Streams, what a model writes, are apart from variables, what it is |
| [27](../adr/0027-grid-paths-in-the-run-file.md) | The run file says where a grid's files are |
| [31](../adr/0031-nominal-resolution-belongs-to-the-grid.md) | The nominal resolution belongs to the grid |
| [49](../adr/0049-as-many-cells-as-the-label-says.md) | A grid has as many cells as its label is registered with |
| [53](../adr/0053-a-stream-can-name-its-reader.md) | A stream can name its own reader |
| [54](../adr/0054-categories-go-by-name.md) | Land use types and other categories go by name, never by position |
| [55](../adr/0055-a-stream-says-what-its-categories-are.md) | A stream says what the categories in its files are in CMIP's names |
| [60](../adr/0060-a-mask-comes-from-a-variable.md) | A mask, such as land, comes from a variable of the model, and the run applies it |
| [63](../adr/0063-one-output-on-several-grids.md) | An output that exists on several grids has the grid's name behind its own |
| [73](../adr/0073-a-mask-that-changes-in-time.md) | A mask may change in time, such as where there is snow |
| [75](../adr/0075-a-value-outside-a-mask.md) | A variable can have a value outside a mask that changes, such as the area of the snow |
| [89](../adr/0089-an-input-made-by-a-recipe.md) | An input can be made by a recipe of its own, also from another grid if no cells are left |

## Recipes, units and meaning

| Record | Decision |
|---|---|
| [4](../adr/0004-recipes-are-expressions.md) | A recipe is one expression |
| [6](../adr/0006-units.md) | Units come from the file, and a correction needs a reason |
| [8](../adr/0008-operation-units-and-accumulation.md) | Operations say what they do to units |
| [14](../adr/0014-dimensionless-scales.md) | A scale nobody states is assumed in the open |
| [26](../adr/0026-wind-speed-and-humidity.md) | Wind speed and humidity are operations, and the dew point is over water |
| [66](../adr/0066-positive-on-coordinates-only.md) | The direction of a flux is not written into the file |
| [71](../adr/0071-mass-and-mole-fractions.md) | A mass fraction is not taken for a mole fraction |
| [77](../adr/0077-a-note-after-the-description.md) | The model description can add a note to CMIP's description of an output |
| [81](../adr/0081-numbers-with-a-meaning.md) | An output whose numbers stand for something, such as an ocean, is written in whole numbers with their meanings |

## Time

| Record | Decision |
|---|---|
| [15](../adr/0015-time-methods.md) | How an input was sampled is checked against the output |
| [17](../adr/0017-time-mean-in-recipes.md) | Averaging over time is written in the recipe |
| [22](../adr/0022-no-means-from-point-samples.md) | Snapshots never become a mean |
| [30](../adr/0030-averages-before-a-non-linear-operation.md) | A warning when averages reach an operation that is not linear |
| [39](../adr/0039-extremes-over-time.md) | Maxima and minima over time are made from maxima and minima |
| [41](../adr/0041-monthly-means-of-daily-extremes.md) | Monthly means of daily extremes have climatology bounds and need daily input |
| [57](../adr/0057-the-maximum-of-hourly-means.md) | The maximum hourly precipitation is made from hourly means |
| [58](../adr/0058-the-models-time-step.md) | A stream can say how long the model's time step is |
| [72](../adr/0072-the-change-since-the-step-before.md) | The change since the step before |
| [74](../adr/0074-a-weighted-time-mean.md) | A time mean weighted by something that comes and goes, such as sea ice |
| [76](../adr/0076-a-masked-field-with-its-weight.md) | A field can be missing outside a mask that changes, if its weight in the time mean is 0 there |
| [83](../adr/0083-a-grids-fields-beside-a-mean.md) | A field of the grid has no time axis and may stand beside a mean over time |
| [84](../adr/0084-ten-year-means.md) | A mean over ten years is of 1850 to 1859 and so on, and its file has the year of the middle |
| [94](../adr/0094-snapshots-from-more-frequent-ones.md) | Snapshots can be picked from more frequent ones, and the recipe says so |
| [96](../adr/0096-the-state-at-the-end-of-a-year.md) | A yearly snapshot is the state at the end of its year, stamped on January 1 of the next |
| [97](../adr/0097-inputs-with-different-time-steps.md) | Inputs with different time steps can be in one recipe if each is taken over time by itself |
| [99](../adr/0099-a-value-over-a-step-given-at-its-end.md) | A value over some hours can be given at their end as a snapshot, where the model description says so |

## Levels and depth

| Record | Decision |
|---|---|
| [10](../adr/0010-generic-levels-from-the-grid.md) | The grid says what a generic level is |
| [18](../adr/0018-ocean-surface-layer.md) | The ocean surface is the uppermost layer, as it is |
| [25](../adr/0025-below-the-ground.md) | What is below the ground is left out in the recipe, with the surface pressure |
| [28](../adr/0028-bounds-of-a-layer.md) | A value that stands for a layer is written with its bounds |
| [56](../adr/0056-levels-with-a-formula.md) | Levels with a formula: the table names the terms, the grid and the stream give them |
| [62](../adr/0062-the-edges-of-the-layers.md) | Values at the edges of the ocean's layers are brought into them by the recipe |
| [78](../adr/0078-a-value-at-a-depth.md) | A recipe can take the value at a depth, between the level above and the one below |
| [79](../adr/0079-no-value-at-the-sea-floor.md) | A model's value at the sea floor can be set to missing, where it isn't one |
| [80](../adr/0080-a-weighted-mean-over-depth.md) | A mean from the surface down to a depth, weighted by something in the water |
| [82](../adr/0082-the-edges-between-the-atmospheres-levels.md) | Values at the edges between the atmosphere's levels are written there, without bounds |
| [85](../adr/0085-over-the-depth-of-the-ocean.md) | Values at the sea floor, and means and sums over the depth, are operations; a layer that the depth cuts counts by its part above |
| [88](../adr/0088-a-grid-field-between-the-layers.md) | A grid can give a field at the edges between the layers, for data that is there too |
| [92](../adr/0092-one-pressure-level.md) | A recipe can take one pressure level, which has to be there |
| [95](../adr/0095-surface-fields-beside-model-levels.md) | A stream on model levels can hold surface fields too, and give outputs without levels |
| [100](../adr/0100-the-content-of-the-oceans-layers.md) | The heat or salt in the ocean's layers is an operation that counts depths from the top of the water, and CMIP's pressures stand for depths |

## Regions and transports

| Record | Decision |
|---|---|
| [21](../adr/0021-regions.md) | A region is a cut, made last |
| [38](../adr/0038-the-global-mean.md) | The global mean is an operation, and the recipe names the cell areas |
| [50](../adr/0050-the-label-of-one-number.md) | An output that is one number for its region has the label of a single cell |
| [52](../adr/0052-numbers-the-model-has-made.md) | The model description says for which region a model's own mean or sum is |
| [86](../adr/0086-transports-across-latitudes.md) | Transports across latitudes follow the sides of the model's cells, and a basin has a value only where its path runs from coast to coast |
| [87](../adr/0087-the-overturning.md) | The overturning is summed from the sea floor up, along the same paths, with the minus of its definition |
| [90](../adr/0090-the-overturning-by-density.md) | The overturning by density is what flows into the cells north of a latitude, less what comes through a basin's other openings |
| [91](../adr/0091-sums-over-a-region.md) | A sum over a region takes the region from the output's name |
| [93](../adr/0093-means-around-a-latitude.md) | A mean around each latitude is made from a regular grid, and keeps its label |
| [98](../adr/0098-values-on-the-cells-of-another-grid.md) | A recipe can put values on the cells of another grid, if the model's own has no label |

## Checks and warnings

| Record | Decision |
|---|---|
| [23](../adr/0023-rules-taken-from-cmor.md) | Rules taken from CMOR |
| [35](../adr/0035-the-values-are-shown.md) | The values are shown to a person |
| [47](../adr/0047-related-outputs-are-checked-against-each-other.md) | Related outputs, such as a monthly mean and its days, are checked against each other |
| [59](../adr/0059-values-where-there-should-be-none.md) | A warning when an output for land has values everywhere |
| [64](../adr/0064-areas-that-are-missing.md) | A note when the file with the cells' area is missing |
| [65](../adr/0065-a-name-that-is-there-twice.md) | A name that is twice in a YAML file is refused |
| [67](../adr/0067-the-types-of-coordinates.md) | Coordinates are checked against the data type in CMIP's table |
| [68](../adr/0068-files-that-are-joined-agree.md) | Files that are joined over time must agree |
| [69](../adr/0069-an-output-has-values.md) | An output without a value fails, and a time step without one gets a warning |
| [70](../adr/0070-unusual-but-right-gets-a-warning.md) | What is unusual but can be right gets a warning, such as years beyond the experiment |

## Running and records

| Record | Decision |
|---|---|
| [29](../adr/0029-outputs-side-by-side.md) | Outputs run side by side, a process each |
| [32](../adr/0032-the-record-says-which-code.md) | The run record says which code made the file |
| [33](../adr/0033-continuing-a-run.md) | A run continues only with files it would make the same way |
| [34](../adr/0034-a-history-of-runs.md) | Each run leaves a history, failures included |
| [36](../adr/0036-status-reads-no-model-output.md) | The status of a run file is found without reading model output |
| [37](../adr/0037-comparing-two-versions.md) | Two versions are compared file by file, without a tolerance |
| [40](../adr/0040-a-long-run-as-several-files.md) | A long run is written as several files, cut between years |
| [42](../adr/0042-a-longer-run-keeps-its-files.md) | A longer run keeps the files of the shorter one |
| [43](../adr/0043-a-run-says-how-far-it-is.md) | A run says how far it is, while it is going |
| [44](../adr/0044-files-side-by-side.md) | Files run side by side, the most work first |
| [45](../adr/0045-as-many-as-fit.md) | As many files at a time as there are cores and memory for |
| [46](../adr/0046-a-killed-run-is-told-from-one-that-goes-on.md) | A run says where it is, so a killed one can be told from one that goes on |
| [48](../adr/0048-the-record-has-size-and-date-of-each-input.md) | The record has the size and date of each input file |
| [51](../adr/0051-step-by-step-in-python.md) | An output can be made step by step in Python, and only a run writes files |
| [101](../adr/0101-the-files-a-grid-is-read-from.md) | A grid provider can say which files it reads |
| [102](../adr/0102-chunks-that-can-be-joined.md) | The files of an output have chunks of one size, so that they can be joined without copying |

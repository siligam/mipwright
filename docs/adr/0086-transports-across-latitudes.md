# 86. Transports across latitudes, for each ocean basin

Status: accepted, 2026-12-30.

Context: CMIP7 asks how much heat and salt the ocean carries northward across each latitude (`hfbasin`, `sltbasin` and their parts), for
three basins: Atlantic with Arctic, Indian with Pacific, and all oceans. The dimensions are `latitude basin time`. mipwright can't
describe these outputs yet, for three reasons: it refuses a latitude without a longitude, no axis kind takes `basin`, and the result isn't
on the grid of its input.

The number itself needs care too. CMIP wants the sum "along a zig-zag grid path": along the sides of the model's own cells, so that the
water that crosses adds up. Averaging or interpolating the velocity to latitudes first loses that. And the path has directions, so the
flow and the path must use the same ones. A model with a rotated grid may write its velocities in geographic directions and its mesh file
in rotated ones. The product then looks like a transport and isn't one.

Decision:

- **A grid can give paths.** For each latitude, a path is a list of pieces: which cell the flow is taken from, and how many metres of the
  path in that cell count for the eastward and for the northward flow. Each piece says which basins it belongs to. The grid provider makes
  them, because only it knows the shape of the cells. They are in geographic directions, always. So is the flow: the model
  description says so.
- **One operation, `across_latitudes(eastward, northward)`**, multiplies the flow by the pieces and sums them for each latitude and basin.
  It takes a flow that is already summed over the depth. In one that still has its layers, a cell below the sea floor would look like a
  missing value on the path. So the heat transport is
  `across_latitudes(depth_integral(utemp, thickness), depth_integral(vtemp, thickness))` times the heat capacity of a volume of seawater,
  a factor in the recipe. The operation knows nothing about triangles.
- **The temperature is in degrees Celsius**, as CMIP says for `hfbasin`. Water flows through the Bering Strait, so the net flow in a single basin
  isn't 0, and its heat transport depends on where the temperature scale begins.
- **A basin has a value only where its path runs from coast to coast.** Where the path ends in open water at the border to another basin,
  the value is missing. In the Southern Ocean the basins are open to each other, and a number would depend on where somebody drew the border.
  The provider finds these latitudes from the basins of the cells; nobody writes a latitude down.
- **The latitudes are the middles of bands of one degree**, from 89.5 S to 89.5 N, with the edges as bounds. The value is the transport
  across the middle.
- **The grid label is `g262`**, "basin by latitude". It follows from `hyb` in the branded name, as the label of a single number follows
  from `hm` (ADR 50), and the official checker recommends this type. `g239` is also possible, 180 bands of one degree, but says nothing about
  basins. `nominal_resolution` and `grid` still describe the model's grid.

New in the core, each usable without the others:

- A kind for a latitude without a longitude. The zonal means of the atmosphere need the same axis; how they are made is not decided here.
- The basins, with their names in `sector`: the kind for the land use types takes them too. Lines across a strait stay refused.

How it is tested, with made-up data: a flow whose transport can be worked out by hand; a flow without divergence, which has to add up to 0
across every latitude; a path turned by an angle, which has to change the result; and a basin with an open end, which has to be missing.

Rejected:

- Regridding to a regular grid, then a sum along each row. It needs no paths, but the flow no longer adds up. The error in the
  volume is multiplied by the heat in it and can be as large as the transport.
- The surface heat flux minus the change in heat, summed from the south. It is a good check from outside, but CMIP asks for the transport, and
  all errors add up on the way north.
- A field on all cells for every latitude and basin. It is simple, and nearly all of it is 0: some gigabytes for a mesh of half a
  million triangles.
- Values for the basins all the way to Antarctica, along the borders in the mask. They look complete, and nobody could compare them
  with another model.

Not decided here:

- The parts of the transport due to the overturning and the gyre (`htovovrt`, `htovgyre`). They need a mean of the temperature along the
  path, and it has to be settled what that is when the path zig-zags.
- The overturning itself (`msftm`). It can be summed from the vertical velocity instead, and needs the area of the cells at the edges of the
  layers.
- `hfbasin` asks for all processes. Where a model's heat flux leaves out the diffusion along the layers of equal density, the file needs a
  note (ADR 77).

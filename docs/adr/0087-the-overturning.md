# 87. The overturning, on depth

Status: proposed, 2026-12-30.

Context: CMIP7 asks for the meridional overturning of the ocean as a mass streamfunction, for each latitude, depth and basin: `msftm`, and
the part of it due to the parameterized eddies, `msftmmpa`. [Griffies et al. (2016)](https://doi.org/10.5194/gmd-9-3231-2016), appendix I6,
define it: minus the integral of the northward mass flow, around the basin and from the sea floor up to the depth `z`. The flow is the
residual mean, so what the model resolves and its eddy-induced velocity together. ADR 86 has the paths across the latitudes. Its operation
takes a flow that is already summed over the depth, because a cell below the sea floor would look like a missing value on the path.

Decision: one new operation, **`overturning(eastward, northward, thickness)`**.

- **It sums from the sea floor up, and then along the path.** In each cell, the flow times the thickness is summed from the floor to the
  middle of every layer. Below the floor nothing flows, so that sum is 0 there, and not missing. Then the sums go along the paths of ADR 86.
- **The sign is that of the definition.** Water that goes north near the surface and comes back south at depth gives a positive value. The
  minus is in the operation, so no recipe can forget it.
- **The value is at the middle of a layer**, the depth that the file says. The flow is the same through all of a layer, so the sum is
  linear inside it. Half of the layer counts, and that is exact.
- **It is 0 at the sea floor. At the surface it is minus the net flow across the latitude**, which isn't 0: water flows through the Bering
  Strait, and rain and rivers add some. The uppermost value is near that number.
- **Missing** is a depth where the path has no water at all, a basin whose path has an open end (ADR 86), and every layer from a cell upward
  that has water but no value, so it is noticed.
- **The eddies are added in the recipe**: `overturning(u + bolus_u, v + bolus_v, thickness)` for `msftm`, and `bolus_u` and `bolus_v`
  alone for `msftmmpa`. The density is a factor in the recipe, as for the transports of heat and salt.

How it is tested, with made-up data: a flow worked out by hand, with a cell that ends above the others; a circulation that closes, which
has to be 0 at the surface; and the net flow, which has to be what `across_latitudes` gives.

Rejected:

- The vertical velocity times the area, summed over all cells north of the latitude. For the whole ocean it is the same by continuity,
  and it is a good check. A single basin has an opening in the north, the Bering Strait, and what flows through it is lost. It is
  also a sum over a hemisphere, in which small errors add up.
- Letting `across_latitudes` take a flow with layers. It couldn't tell a cell below the sea floor from one whose value is missing.
- A sum from the surface down. It differs by the net flow, so a basin that isn't closed would get a transport at the sea floor.
- The values at the edges between the layers. The sum is made there, but CMIP asks for `olevel`, whose levels have bounds.

Not decided here:

- The overturning on layers of equal density (`rho`). It needs the flow sorted by density in every time step of the model, and an axis kind.
- The parts of the heat transport due to the overturning and the gyre, as in ADR 86.

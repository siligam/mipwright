# Explore an output

Choose one of the outputs that mipwright can write for AWI-ESM3, and see what it is made from: the
model's files, the recipe, and what CMIP asks for. [The journey of one output](journey.md) tells the same for
`tas`, stage by stage and with the numbers.

<div class="mw-explore" data-outputs="../data/outputs.json" data-recipes="../reference/recipes/" markdown="0">
<p class="mw-explore-off">This part needs JavaScript, and the list of outputs that is made with the site.</p>
<div class="mw-explore-on" hidden>
<div class="mw-examples" role="group" aria-label="Examples">
<button type="button" data-output="atmos.tas.tavg-h2m-hxy-u.mon.glb">Air temperature: just a name</button>
<button type="button" data-output="ocnBgchem.phyc.tavg-ol-hxy-sea.mon.glb">Phytoplankton: a sum</button>
<button type="button" data-output="atmos.sfcWind.tavg-h10m-hxy-u.3hr.glb">Wind speed: from hourly wind</button>
<button type="button" data-output="seaIce.siu.tavg-u-hxy-si.mon.glb">Ice velocity: weighted by the ice</button>
<button type="button" data-output="ocean.areacello.ti-u-hxy-u.fx.glb">Cell area: from the grid alone</button>
<button type="button" data-output="ocean.msftm.tavg-rho-hyb-sea.mon.glb">Overturning: several steps</button>
</div>
<div class="mw-pick">
<label>Search <input type="search" placeholder="tas, sea ice, day" autocomplete="off"></label>
<label><span class="mw-count" aria-live="polite">Outputs</span> <select></select></label>
</div>
<h2 class="mw-name"></h2>
<div class="mw-cards">
<section class="mw-card mw-c-model" data-card="files"><h3>The model's files</h3><div></div></section>
<section class="mw-card mw-c-model" data-card="grid"><h3>The grid</h3><div></div></section>
<section class="mw-card mw-c-recipe" data-card="recipe"><h3>The recipe</h3><div></div></section>
<section class="mw-card mw-c-spec" data-card="spec"><h3>What CMIP asks for</h3><div></div></section>
<section class="mw-card mw-c-core" data-card="finish"><h3>Finishing</h3><div></div></section>
</div>
</div>
</div>

Each colour is someone else's knowledge. Green comes from the [model description](plugin/model.md),
orange from the [recipe](using/recipes.md), and blue from the CMIP tables. Nobody writes the purple part: mipwright
finds the [kind of each axis](concepts/axis-kinds.md) from the output's name and the grid.

The list is made from AWI-ESM3's recipes each time this site is built, with the same code that `mipwright run`
uses. So it shows what mipwright does today. It reads none of the model's files, and can't say whether a run has
them: that is what [`mipwright diagnose`](using/diagnose.md) is for.

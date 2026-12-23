<!-- The site shows these when you point at the word. The build adds this file to every page.
     Upper and lower case count, and a plural needs its own line. -->

*[ADR]: Architecture decision record: a short page on one decision and its reasons
*[CF]: The Climate and Forecast conventions: common rules for names, units and attributes in netCDF files
*[CMOR]: Climate Model Output Rewriter, a tool for writing CMIP files. mipwright uses its tables, not the tool
*[FESOM]: The ocean and sea-ice model in AWI-ESM3. Its grid is a mesh of triangles
*[OpenIFS]: The atmosphere model in AWI-ESM3, made by ECMWF
*[REcoM]: The ocean biogeochemistry model in AWI-ESM3
*[XIOS]: The library through which AWI-ESM3 and other climate models write their output
*[axis kind]: A module that knows one sort of axis, such as time or depth, and how to write and check it
*[axis kinds]: Modules that each know one sort of axis, such as time or depth, and how to write and check it
*[branded name]: CMIP7's full name of an output, in five parts: realm, variable, branding, frequency, region
*[canonical form]: The one layout in memory that data from every model is brought into, before recipes work on it
*[conformance kit]: Ready-made tests that every model plugin should pass
*[data request]: The list of all outputs CMIP7 asks for
*[finishing]: The fixed steps after the recipe that give the result CMIP's names, axes and attributes
*[model description]: A YAML file with the facts about a model's output: its grids, streams and variables
*[run record]: A file written for each output. It says what was read, how it was computed and what every check found
*[run records]: Files written for each output. They say what was read, how it was computed and what every check found
*[stream]: A set of the model's files that share a grid, a file name pattern and a frequency
*[streams]: Sets of the model's files. The files of one stream share a grid, a file name pattern and a frequency
*[time method]: How a value was sampled in time: a mean, a maximum, a snapshot and so on

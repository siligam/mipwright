// The page "Explore an output". Its data comes from scripts/docs_outputs.py.
// The site changes pages without loading them anew, and document$ tells of each page that is shown.
document$.subscribe(async () => {
  const box = document.querySelector(".mw-explore")
  if (!box) return
  const reply = await fetch(box.dataset.outputs).catch(() => null)
  if (!reply?.ok) return // the sentence in the page stays
  const { outputs, streams, grids, kinds, operations } = await reply.json()
  const names = Object.keys(outputs)
  const search = box.querySelector("input")
  const select = box.querySelector("select")
  const examples = [...box.querySelectorAll("[data-output]")]

  const safe = (text) => String(text).replace(/[&<>"]/g, (c) => `&#${c.charCodeAt()};`)
  const code = (text) => `<code>${safe(text)}</code>`
  const marked = (text) => safe(text).replace(/`(.+?)`/g, "<code>$1</code>")
  const line = (html) => `<p>${html}</p>`
  const unique = (list) => [...new Set(list)]
  const card = (name, lines) => {
    box.querySelector(`[data-card="${name}"] div`).innerHTML = lines.filter(Boolean).map(line).join("")
  }
  const operation = (name) =>
    name in operations ? `<a href="${box.dataset.recipes}#${operations[name]}">${code(name)}</a>` : code(name)

  const limit = (word, value) => (value === null ? "" : ` ${word} ${code(value)}`)
  const before = {
    input: (name, { recipe }) => `Made first: ${code(`${name} = ${recipe}`)}`,
    mask: (name, { recipe, above, below }) => `Mask ${code(name)}: only where ${code(recipe.replaceAll("`", ""))} is
      ${[limit("above", above), limit("below", below)].filter(Boolean).join(" and")}`,
    term: (name, { recipe }) => `For the levels: ${code(`${name} = ${recipe}`)}`,
  }

  function show(name) {
    const output = outputs[name]
    const first = Object.entries(output.first)
    const parts = [output, ...first.map(([, part]) => part)]
    const inputs = parts.flatMap((part) => part.inputs)
    const fields = unique(parts.flatMap((part) => part.fields))

    box.querySelector(".mw-name").textContent = output.title
    card("files", unique(inputs.map(([, stream]) => stream)).map((stream) => {
      const from = inputs.filter((input) => input[1] === stream)
      return `${unique(from.map(([input]) => input)).map(code).join(", ")} from ${code(streams[stream].files)}
        <small>stream ${code(stream)}, ${safe(streams[stream].frequency)},
        reader ${unique(from.map(([, , reader]) => reader)).map(code).join(", ")}</small>`
    }))
    if (!inputs.length) card("files", ["None: the grid has all that is needed."])
    card("grid", [
      ...unique(parts.map((part) => part.grid)).map((grid) =>
        `${code(grid)} <small>${safe(grids[grid].description)}, label ${code(grids[grid].label)}</small>`),
      fields.length && `It gives ${fields.map(code).join(", ")}.`,
    ])
    const used = unique(parts.flatMap((part) => part.operations))
    card("recipe", [
      `<code class="mw-recipe">${safe(output.recipe)}</code>`,
      ...first.map(([made, part]) => before[part.as](made, part)),
      used.length && `Operations: ${used.map(operation).join(", ")}`,
    ])
    card("spec", [
      code(name),
      `Units ${code(output.units)}`,
      output.cell_methods && `Cell methods ${code(output.cell_methods)}`,
      `Axes ${output.axes.map(([axis]) => code(axis)).join(", ")}`,
    ])
    card("finish", output.axes.map(([axis, kind]) =>
      `${code(axis)} by the kind ${code(kind)} <small>${marked(kinds[kind])}</small>`))

    select.value = name
    examples.forEach((button) => button.setAttribute("aria-pressed", button.dataset.output === name))
    const address = new URL(location.href)
    address.searchParams.set("output", name)
    history.replaceState(history.state, "", address)
  }

  function list() {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean)
    const fit = names.filter((name) => {
      const text = `${name} ${outputs[name].title}`.toLowerCase()
      return words.every((word) => text.includes(word))
    })
    select.innerHTML = fit.map((name) =>
      `<option value="${safe(name)}">${safe(name)}: ${safe(outputs[name].title)}</option>`).join("")
    box.querySelector(".mw-count").textContent = `${fit.length} output${fit.length === 1 ? "" : "s"}`
    return fit
  }

  search.addEventListener("input", () => {
    const [name] = list()
    if (name) show(name)
  })
  select.addEventListener("change", () => show(select.value))
  examples.forEach((button) => button.addEventListener("click", () => {
    search.value = ""
    list()
    show(button.dataset.output)
  }))

  list()
  const asked = new URL(location.href).searchParams.get("output")
  show(asked in outputs ? asked : examples[0].dataset.output)
  box.querySelector(".mw-explore-off").hidden = true
  box.querySelector(".mw-explore-on").hidden = false
})

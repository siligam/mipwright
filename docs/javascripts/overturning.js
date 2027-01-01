// The page "The overturning, with small numbers": the calculation for a latitude of your choice. The numbers
// are those of the page's first table, and tests/test_docs_overturning.py compares its last one with mipwright.
document$.subscribe(() => {
  const box = document.querySelector(".mw-overturning")
  if (!box) return
  const table = box.querySelector("table")
  const number = (cell) => Number(cell.textContent.trim().replace("−", "-"))
  const rows = [...table.tBodies[0].rows].map(({ cells: [name, ...rest] }) => {
    const numbers = rest.map(number)
    return { name: name.textContent, strait: numbers.pop(), bands: numbers }
  })
  const latitudes = ["0°", "20° N", "40° N", "60° N"]

  const minus = (n) => String(n).replace("-", "−")
  const added = (list) => list.map((n, i) => (i === 0 ? minus(n) : n < 0 ? `− ${-n}` : `+ ${n}`)).join(" ")
  const total = (list) => list.reduce((a, b) => a + b, 0)
  const sum = (list) => (list.length > 1 ? `${added(list)} = <b>${minus(total(list))}</b>` : `<b>${minus(list[0])}</b>`)

  const place = box.querySelector(".mw-overturning-try")
  place.innerHTML = `<p><b>Try it.</b> The numbers that count are marked in the table above.</p>
    <div class="mw-examples" role="group" aria-label="Latitude">
      ${latitudes.map((name) => `<button type="button">${name}</button>`).join("")}
      <label><input type="checkbox"> Forget the strait</label>
    </div>
    <div class="md-typeset__scrollwrap"><div class="md-typeset__table"><table>
      <thead><tr><th>Density</th><th>1. North of it</th><th>2. Crossed it</th><th>3. With all denser ones, times −1</th></tr></thead>
      <tbody aria-live="polite"></tbody>
    </table></div></div>`
  const buttons = [...place.querySelectorAll("button")]
  const forget = place.querySelector("input")
  let chosen = 2

  function show() {
    const north = rows.map((row) => row.bands.slice(chosen))
    const strait = rows.map((row) => (forget.checked ? 0 : row.strait))
    const crossed = north.map((list, k) => total(list) - strait[k])
    place.querySelector("tbody").innerHTML = rows.map(({ name }, k) => {
      const denser = crossed.slice(k).reverse()
      const taken = strait[k] ? sum([total(north[k]), -strait[k]]) : `<b>${minus(crossed[k])}</b>`
      return `<tr><td>${name}</td><td>${sum(north[k])}</td><td>${taken}</td>
        <td>−(${added(denser)}) = <b>${minus(0 - total(denser))}</b></td></tr>`
    }).join("")
    buttons.forEach((button, i) => button.setAttribute("aria-pressed", i === chosen))
    for (const row of table.tBodies[0].rows) {
      [...row.cells].slice(1, -1).forEach((cell, i) => cell.classList.toggle("mw-counts", i >= chosen))
    }
  }

  buttons.forEach((button, i) => button.addEventListener("click", () => { chosen = i; show() }))
  forget.addEventListener("change", show)
  show()
  place.hidden = false
})

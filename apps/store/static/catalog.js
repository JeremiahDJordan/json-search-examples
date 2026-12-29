export function catalog({ $, escape, params, request, trace, cards, input, meaning }) {
  $("catalog").hidden = document.querySelector(".cat-strip").hidden = false
  const sidebar = $("facet-sidebar")
  const drawer = $("mobile-filter-drawer")
  const phone = matchMedia("(max-width: 820px)")
  function placeFilters() {
    drawer.close()
    $(phone.matches ? "mobile-facet-body" : "desktop-filters").append(sidebar)
  }
  placeFilters()
  phone.onchange = placeFilters
  $("mobile-filter-btn").onclick = () => drawer.showModal()

  const opened = new Set(["category", "in_stock", "price"])
  const titles = {in_stock: "Availability", "specs.waterproof_mm": "Waterproof rating",
    "specs.volume_l": "Minimum volume", "specs.ip_rating": "Weather seal"}
  const sort = $("sort-select")
  const summary = $("results-summary")
  const banner = $("catalog-banner")
  const grid = $("product-grid")
  const pager = $("pager-bar")
  let facets = {}, cursor, controller, used
  for (const key of ["cursor", "include_facets", "facets_only", "groups", "page_size"]) params.delete(key)

  function select(key, value) {
    if (key === "category") {
      for (const name of [...params.keys()]) {
        if (name === "size" || name.startsWith("specs.")) params.delete(name)
      }
    }
    if (!value || value === params.get(key)) params.delete(key)
    else params.set(key, value)
    if (key === "q") { params.delete("mode"); params.delete("sort") }
    drawer.close()
    load()
  }
  function clear() {
    for (const name of [...params.keys()]) params.delete(name)
    drawer.close()
    load()
  }

  function buttons(key) {
    return facets[key].map(({value, label, count}) => {
      const dot = key === "color" ? `<span class="color-dot swatch-${escape(value)}"></span>` : ""
      return `<button class="facet-option" data-key="${escape(key)}" value="${escape(value)}"
          aria-pressed="${params.get(key) === String(value)}">
          <span>${dot}${escape(label)}</span><span class="facet-count">${escape(count ?? "")}</span></button>`
    }).join("")
  }

  function renderFilters() {
    const active = document.activeElement
    const restore = active?.dataset.key
    sidebar.innerHTML = `<div class="facet-header"><h2 class="facet-heading">Refine gear</h2>
      <button class="btn btn-sm" id="reset">Reset</button></div>
      <p class="facet-note">${used === "hybrid" ? "Counts are unavailable for combined rankings." :
        "Open a group to count matches. Counts are exact unless a slow count stops at 100+."}</p>`
    $("reset").onclick = clear
    for (const key of Object.keys(facets)) {
      const title = titles[key] || key.replace("specs.", "").replaceAll("_", " ")
      const group = document.createElement("details")
      group.className = "facet-group"
      group.open = opened.has(key)
      group.innerHTML = `<summary class="facet-group-title">${escape(title)}</summary><div>${buttons(key)}</div>`
      group.ontoggle = async () => {
        if (!group.isConnected || group.open === opened.has(key)) return
        if (!group.open) { opened.delete(key); return }
        opened.add(key)
        if (sidebar.hasAttribute("aria-busy")) return load()
        if (used === "hybrid") return
        const target = group.lastElementChild
        target.textContent = "Counting…"
        try {
          const data = await fetchPage({groups: key, facets_only: true})
          if (!group.isConnected || !group.open) return
          facets[key] = data.facets[key]
          target.innerHTML = buttons(key)
          trace(data.trace, "Count " + title)
        } catch (error) {
          target.textContent = error.message + " Reopen to retry."
        }
      }
      sidebar.append(group)
    }
    if (restore) {
      const match = [...sidebar.querySelectorAll("button")].find(b => b.dataset.key === restore && b.value === active.value)
      match?.focus({preventScroll: true})
    }
    const chips = []
    for (const [key, value] of params) {
      if (key === "sort" || key === "mode") continue
      const label = facets[key]?.find(item => String(item.value) === value)?.label || value
      const name = key === "q" ? (used === "hybrid" ? "By meaning" : "Search") : key.replace("specs.", "").replaceAll("_", " ")
      const text = escape(name + " · " + label)
      chips.push(`<button class="active-chip" data-key="${escape(key)}" aria-label="Remove ${text}">${text} ×</button>`)
    }
    $("active-filters").innerHTML = chips.join("")
  }
  function choose(event) {
    const button = event.target.closest("[data-key]")
    if (button) select(button.dataset.key, button.value)
  }
  sidebar.onclick = $("active-filters").onclick = choose

  function fetchPage(extra) {
    const query = new URLSearchParams(params)
    for (const [key, value] of Object.entries(extra)) query.set(key, value)
    return request("/api/products?" + query, {signal: controller.signal})
  }
  function sync() {
    input.value = params.get("q") || ""
    $("search-clear-btn").classList.toggle("visible", !!input.value)
    sort.value = params.get("sort") || (input.value ? "relevance" : "rating")
    meaning.ariaPressed = String(params.get("mode") === "hybrid")
    document.querySelectorAll("[data-category]").forEach(tab => {
      tab.ariaPressed = String(tab.dataset.category === (params.get("category") || ""))
    })
    history.replaceState(null, "", params.size ? "/?" + params : "/")
  }
  async function load(append = false) {
    if (!append) {
      controller?.abort()
      controller = new AbortController()
      cursor = null
      sync()
      summary.textContent = "Searching…"
      $("empty-state").hidden = true
      grid.replaceChildren()
      $("active-filters").replaceChildren()
      sidebar.setAttribute("aria-busy", "true")
    }
    const signal = controller.signal
    pager.replaceChildren()
    banner.replaceChildren()
    try {
      const data = await fetchPage(append ? {cursor, include_facets: false} : {groups: ""})
      if (signal.aborted) return
      used = data.mode_used
      if (used !== "hybrid" && params.has("mode")) { params.delete("mode"); sync() }
      const pageLabel = append ? "Next page" : used === "hybrid" ? "Text and meaning, fused by rank" : "Catalog"
      const pageTrace = data.trace
      trace(pageTrace, pageLabel)
      cursor = data.next_cursor
      if (!append) {
        facets = data.facets
        renderFilters()
        sidebar.removeAttribute("aria-busy")
      }
      if (data.fuzzy) banner.innerHTML = '<p class="notice-banner">No exact product number. Showing close matches.</p>'
      cards(grid, data.products, append)
      const count = grid.children.length
      summary.textContent = "Showing " + count + (count === 1 ? " item" : " items") +
        (used === "hybrid" ? " · Text + meaning" : "")
      $("empty-state").hidden = !!(count || cursor)
      $("empty-try-meaning-btn").hidden = !params.get("q") || used !== "keyword"
      if (cursor) {
        pager.innerHTML = '<button class="btn btn-primary" id="show-more-btn">Show more products</button>'
        $("show-more-btn").onclick = () => load(true)
      } else if (count) {
        pager.textContent = data.capped ? "Top 1,000 shown. Narrow the search or sort by price." :
          used === "hybrid" ? "End of recommendations" : "End of matching products"
      }
      if (!append && used !== "hybrid" && opened.size) {
        const groups = [...opened].filter(key => key in facets)
        if (groups.length) {
          fetchPage({groups: groups.join(","), facets_only: true}).then(facetData => {
            if (signal.aborted) return
            for (const key of groups) facets[key] = facetData.facets[key]
            renderFilters()
            trace([...pageTrace, ...facetData.trace], pageLabel)
          }).catch(() => {})
        }
      }
    } catch (error) {
      if (signal.aborted) return
      if (!append) { sidebar.replaceChildren(); summary.textContent = "Search unavailable" }
      const target = append ? pager : banner
      target.innerHTML = `<p class="error-banner">${escape(error.message)}</p>
        <button class="btn">Restart search</button> <button class="btn">Clear filters</button>`
      target.querySelector("button").onclick = () => load()
      target.lastElementChild.onclick = clear
    } finally {
      if (!signal.aborted) sidebar.removeAttribute("aria-busy")
    }
  }
  function search(q, hybrid) {
    if (q) params.set("q", q)
    else params.delete("q")
    if (q && hybrid) params.set("mode", "hybrid")
    else params.delete("mode")
    params.delete("sort")
    load()
  }
  $("empty-clear-btn").onclick = clear
  $("empty-try-meaning-btn").onclick = () => search(input.value, true)
  sort.onchange = () => {
    params.set("sort", sort.value)
    if (sort.value !== "relevance") params.delete("mode")
    load()
  }
  document.querySelectorAll("[data-category]").forEach(tab => {
    tab.onclick = () => {
      if (tab.dataset.category !== (params.get("category") || "")) select("category", tab.dataset.category)
    }
  })
  document.querySelectorAll("[data-sample-query]").forEach(button => {
    button.onclick = () => search(button.dataset.sampleQuery, button.dataset.sampleMode === "hybrid")
  })
  load()
  return search
}

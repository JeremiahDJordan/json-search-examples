export function product({ $, escape, money, request, trace, picture, cards, add }) {
  $("product").hidden = false
  const detail = $("product-detail")
  const same = $("same-cat-toggle")
  const sku = location.pathname.split("/").at(-1)
  let size
  async function load() {
    same.disabled = true
    try {
      const data = await request(`/api/products/${sku}?same_category=${same.checked}`)
      const p = data.product
      trace(data.trace, "Product and similar items")
      document.title = p.name + " — Tarn & Timber"
      $("product-breadcrumb").innerHTML = `<a href="/">All Gear</a> /
        <a href="/?category=${encodeURIComponent(p.category)}">${escape(p.category_label)}</a> / ${escape(p.name)}`
      const facts = {...p.specs, materials: p.materials.join(", "), colors: p.colors.join(", "),
        tags: p.tags.join(", "), added: new Date(p.created_at.$date).toISOString().slice(0, 10)}
      detail.innerHTML = `<div class="detail-grid">
        <div class="detail-visual">${picture(p)}</div>
        <div class="detail-info">
          <div class="card-eyebrow">${escape(p.brand)} <span class="card-sku">${escape(p.sku)}</span></div>
          <h1 class="detail-title">${escape(p.name)}</h1>
          <span class="card-rating">★ ${p.rating.toFixed(1)} · ${Number(p.review_count)} reviews</span>
          <div class="detail-price-row"><strong class="detail-price">${money(p.price)}</strong>
            <span class="stock-pill ${p.in_stock ? "in" : "out"}">${p.in_stock ? Number(p.stock) + " available" : "Sold out"}</span>
          </div>
          <p>${escape(p.description)}</p>
          <div class="size-grid" role="group" aria-label="Size"></div>
          <div class="detail-actions">
            <button id="detail-add-btn" class="btn btn-primary" ${p.in_stock ? "" : "disabled"}>Add to pack</button>
            <a class="btn" href="/admin?sku=${encodeURIComponent(p.sku)}">Edit price &amp; stock</a>
          </div>
          <table class="specs-table" aria-label="Product specifications">
            ${Object.entries(facts).map(([key, value]) => `<tr>
              <th>${escape(key.replaceAll("_", " "))}</th><td>${escape(value)}</td></tr>`).join("")}
          </table>
        </div></div>`
      const sizes = detail.querySelector(".size-grid")
      if (p.sizes.length) {
        sizes.innerHTML = "Size " + p.sizes.map(s => `<button class="size-chip" value="${escape(s)}">${escape(s)}</button>`).join("")
        function pick(value) {
          size = value
          sizes.querySelectorAll("button").forEach(b => b.ariaPressed = String(b.value === size))
        }
        pick(size || p.sizes[0])
        sizes.onclick = event => { if (event.target.value) pick(event.target.value) }
      }
      $("detail-add-btn").onclick = () => add(p, size)
      cards($("similar-grid"), data.similar)
      if (!data.similar.length) $("similar-grid").textContent = "No similar items in this price range."
    } catch (error) {
      detail.innerHTML = `<p class="error-banner">${escape(error.message)}</p><a href="/">Return to catalog</a>`
      $("similar-grid").replaceChildren()
    } finally { same.disabled = false }
  }
  same.onchange = load
  load()
}

export function admin({ $, escape, money, link, picture, request, trace, params }) {
  document.title = "Inventory Admin — Tarn & Timber"
  $("admin").hidden = false
  const query = $("admin-search-input")
  const results = $("admin-results")
  const editor = $("admin-editor")
  let current, products

  function edit(p) {
    results.querySelectorAll("button").forEach(button => button.ariaPressed = String(button.value === p.sku))
    editor.innerHTML = `<div id="saved" role="status"></div>
      <div class="row">${picture(p)}<div><small>${escape(p.sku)}</small><h2>${escape(p.name)}</h2>
      <a href="${link(p)}">View product →</a></div></div>
      <form id="admin-edit-form">
        <div class="split">
          <label class="form-field">Price (USD)
            <input id="edit-price" class="form-input" type="number" step=".01" min=".01" max="10000" required>
          </label>
          <label class="form-field">Stock count
            <input id="edit-stock" class="form-input" type="number" min="0" max="100000" required>
          </label>
        </div>
        <div class="row">
          <button type="button" class="btn btn-sm" id="quick-oos">Out of stock</button>
          <button type="button" class="btn btn-sm" id="quick-restock">Restock (25)</button>
          <button type="button" class="btn btn-sm" id="quick-sale">20% off</button>
        </div>
        <div class="detail-actions"><button class="btn btn-primary" id="admin-save-btn">Save to Cassandra</button>
          <a class="btn" href="/?q=${encodeURIComponent(p.sku)}">Search this SKU</a></div>
      </form><b>Stored JSON</b><pre class="code-block">${escape(JSON.stringify(p, null, 2))}</pre>`
    const price = $("edit-price"), stock = $("edit-stock")
    price.value = p.price
    stock.value = p.stock
    $("quick-oos").onclick = () => stock.value = 0
    $("quick-restock").onclick = () => stock.value = 25
    $("quick-sale").onclick = () => price.value = Math.max(.01, Number(price.value) * .8).toFixed(2)
    $("admin-edit-form").onsubmit = async event => {
      event.preventDefault()
      const form = event.target
      $("admin-save-btn").disabled = true
      try {
        const data = await request("/api/admin/products/" + encodeURIComponent(p.sku), {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify({price: Number(price.value), stock: Number(stock.value)})
        })
        if (!form.isConnected) return
        trace(data.trace, "Inventory update and index check")
        products = products.map(item => item.sku === p.sku ? data.product : item)
        list()
        edit(data.product)
        $("saved").className = "notice-banner"
        $("saved").textContent = "Saved " + p.sku + (data.verified_in_search ?
          ". Price and stock matched in search. Open How made for the write and read." : ". Search did not confirm the change.")
      } catch (error) {
        if (!form.isConnected) return
        $("saved").textContent = error.message
        $("admin-save-btn").disabled = false
      }
    }
  }

  function list() {
    results.innerHTML = products.map(p => `<li>
      <button class="admin-list-item" value="${escape(p.sku)}">
        <span>${escape(p.name)}<small>${escape(p.sku)} · ${escape(p.brand)}</small></span>
        <span class="price">${money(p.price)}<small>${Number(p.stock)} in stock</small></span>
      </button></li>`).join("") || "<li>No matching products.</li>"
    results.querySelectorAll("button").forEach((button, i) => button.onclick = () => edit(products[i]))
  }
  async function search() {
    current?.abort()
    current = new AbortController()
    const q = query.value.trim()
    editor.textContent = "Choose a product to edit."
    results.textContent = "Looking up products…"
    const args = new URLSearchParams({q, page_size: 10, include_facets: false, sort: q ? "relevance" : "newest"})
    try {
      const data = await request("/api/products?" + args, {signal: current.signal})
      trace(data.trace, "Admin lookup")
      products = data.products
      list()
      if (products.length === 1 && !data.fuzzy) edit(products[0])
      if (data.fuzzy) editor.textContent = "Only close matches found. Check the product number before editing."
    } catch (error) {
      if (error.name !== "AbortError") results.textContent = error.message
    }
  }
  query.value = params.get("sku") || ""
  $("admin-search-form").onsubmit = event => { event.preventDefault(); search() }
  search()
}

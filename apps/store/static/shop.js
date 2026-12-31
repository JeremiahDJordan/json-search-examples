import { catalog } from "./catalog.js"
import { product, admin } from "./product.js"

const $ = id => document.getElementById(id)
const money = value => "$" + Number(value).toFixed(2)
const escape = text => String(text).replace(/[&<>"']/g, ch => "&#" + ch.charCodeAt(0) + ";")
const link = p => "/product/" + encodeURIComponent(p.sku)
const params = new URLSearchParams(location.search)

async function request(url, options) {
  const response = await fetch(url, options)
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    const detail = data?.detail
    throw new Error(Array.isArray(detail) ? detail[0].msg : detail || "The shop could not finish the request.")
  }
  return data
}

function formatTraceValue(value) {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return JSON.stringify(value)
  const raw = JSON.stringify(value, null, 2)
  // Keep small leaf clauses (term, range, ids, sort entries) on one line so deeper queries fit in the drawer.
  return raw.replace(/\{\n\s+("[^{}\[\]]+"): (\{[^{}\[\]]+\}|\[[^\[\]]+\]|[^{}\[\]\n]+)\n\s+\}/g,
    (_, k, v) => `{${k}: ${v.replace(/\s*\n\s*/g, " ")}}`)
}

function trace(records, label) {
  const elapsed = records.reduce((sum, row) => sum + row.ms, 0)
  $("trace-btn-meta").textContent = `${records.length} · ${Math.round(elapsed)} ms`
  $("trace-body").innerHTML = `<p>${escape(label)} · ${records.length} statements · ${elapsed.toFixed(1)} ms summed</p>
    <p class="trace-note">Prepared CQL and bound values in order. Cursor contents stay on the server.</p>`
  records.forEach(({name, cql, values, ms, rows, fetch_size}) => {
    const panel = document.createElement("details")
    panel.open = !["count", "count_capped", "save", "resume"].includes(name)
    panel.className = "trace-card"
    panel.innerHTML = `<summary>${escape(name)} · ${ms} ms · ${rows} rows returned</summary>
      <button class="btn btn-sm">Copy</button> ${fetch_size ? "Page size " + fetch_size : ""}
      <pre class="code-block"></pre>`
    const text = cql + "\n" + values.map(formatTraceValue).join("\n")
    panel.querySelector("pre").textContent = text
    panel.querySelector("button").onclick = async event => {
      const button = event.currentTarget
      try { await navigator.clipboard.writeText(text); button.textContent = "Copied" }
      catch { button.textContent = "Select the text to copy" }
    }
    $("trace-body").append(panel)
  })
}

function theme(name) {
  document.documentElement.dataset.theme = name
  const next = name === "light" ? "Dark" : "Light"
  $("theme-toggle").textContent = next
  $("theme-toggle").ariaLabel = `Switch to ${next.toLowerCase()} mode`
  $("theme-toggle").onclick = () => {
    localStorage.setItem("theme", next.toLowerCase())
    theme(next.toLowerCase())
  }
}
theme(localStorage.getItem("theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"))
$("open-trace-btn").onclick = () => $("trace-drawer").showModal()
document.querySelectorAll("[data-close-overlay]").forEach(button => {
  button.onclick = () => button.closest("dialog").close()
})
document.querySelectorAll("dialog").forEach(dialog => {
  dialog.onclick = e => {
    const box = dialog.getBoundingClientRect()
    if (e.target === dialog && (e.clientX < box.left || e.clientX > box.right ||
        e.clientY < box.top || e.clientY > box.bottom)) dialog.close()
  }
})

const shapes = { Trousers: "trousers", Parka: "insulated", Jacket: "jacket", Shell: "jacket",
  Boot: "boot", Runner: "shoe", Sock: "sock", Daypack: "pack", Pack: "pack", Duffel: "duffel",
  Cup: "cup", Kettle: "pot", Pot: "pot", Stove: "stove", Compass: "compass", Knife: "knife",
  Lantern: "lantern", Headlamp: "headlamp", Mug: "mug", Blanket: "blanket" }

function picture(p) {
  const shape = shapes[p.subcategory.split(" ").at(-1)]
  return `<svg class="swatch-${escape(p.colors[0])}" viewBox="0 0 320 260" aria-hidden="true">
    <g fill="none" stroke="var(--primary)" opacity=".16">
      <path d="M-10 210Q80 175 165 205T335 185 M-10 235Q95 200 180 225T335 212"/>
      <circle cx="250" cy="46" r="22"/><circle cx="250" cy="46" r="36"/>
    </g>
    <ellipse cx="160" cy="222" rx="68" ry="10" opacity=".1"/>
    <use href="/static/gear.svg#${shape}" style="--trim:#c5892b"/>
  </svg>`
}

let pack = JSON.parse(localStorage.getItem("pack") || "[]")
function renderPack() {
  pack = pack.filter(item => item.qty > 0)
  localStorage.setItem("pack", JSON.stringify(pack))
  $("cart-count").textContent = pack.reduce((n, item) => n + item.qty, 0)
  $("cart-subtotal").textContent = money(pack.reduce((n, item) => n + item.qty * item.product.price, 0))
  $("cart-checkout-btn").disabled = !pack.length
  $("cart-body").innerHTML = pack.map(({product: p, size, qty}, i) => `
    <div class="cart-item"><div class="cart-thumb">${picture(p)}</div>
      <div class="item-name"><b>${escape(p.name)}</b> ${escape(size)}<br>
        <div class="cart-qty">
          <button data-item="${i}" value="-1" aria-label="Remove one ${escape(p.name)}">−</button>
          ${qty}<button data-item="${i}" value="1" aria-label="Add one ${escape(p.name)}">+</button>
        </div>
      </div>${money(p.price * qty)}</div>`).join("") || "Your pack is empty."
}
function add(p, size = "") {
  const item = pack.find(row => row.product.sku === p.sku && row.size === size)
  if (item) { item.qty++; item.product = p }
  else pack.push({product: p, size, qty: 1})
  renderPack()
  $("cart-drawer").showModal()
}
renderPack()
$("cart-body").onclick = event => {
  const button = event.target.closest("[data-item]")
  if (button) { pack[button.dataset.item].qty += Number(button.value); renderPack() }
}
$("open-cart-btn").onclick = () => $("cart-drawer").showModal()
$("cart-checkout-btn").onclick = () => {
  $("cart-drawer").close()
  $("checkout-demo-summary").textContent = "Saved subtotal " + $("cart-subtotal").textContent
  $("checkout-modal").showModal()
}
$("checkout-clear-btn").onclick = () => {
  pack = []
  renderPack()
  $("checkout-modal").close()
}

function cards(grid, products, append = false) {
  if (!append) grid.replaceChildren()
  for (const p of products) {
    const card = document.createElement("article")
    card.className = "product-card"
    card.innerHTML = `
      <a class="card-media" href="${link(p)}" aria-label="${escape(p.name)}">
        ${picture(p)}
        <div class="card-badges">
          ${p.sources ? `<span class="badge badge-rrf">${escape(p.sources.join(" + "))}</span>` : ""}
          ${p.in_stock ? "" : '<span class="badge badge-stock-out">Out of stock</span>'}
        </div>
      </a>
      <div class="card-body">
        <div class="card-eyebrow">${escape(p.brand)} <span class="card-sku">${escape(p.sku)}</span></div>
        <h3 class="card-title"><a href="${link(p)}">${escape(p.name)}</a></h3>
        <p class="card-desc">${escape(p.description)}</p>
        <div class="card-footer">
          <div class="card-price-block"><b class="card-price">${money(p.price)}</b>
            <span class="card-rating">★ ${p.rating.toFixed(1)} (${Number(p.review_count)})</span>
          </div>
          <button class="btn btn-sm btn-primary" ${p.in_stock ? "" : "disabled"}>
            ${p.in_stock ? "Add to pack" : "Sold out"}
          </button>
        </div>
      </div>`
    card.querySelector("button").onclick = () => {
      if (p.sizes.length) location.href = link(p)
      else add(p)
    }
    grid.append(card)
  }
}

const input = $("global-search-input")
const meaning = $("meaning-toggle-btn")
const list = $("suggest-list")
const ui = { $, escape, link, money, params, request, trace, picture, cards, add, input, meaning }
let search = (q, hybrid) => {
  location.href = "/?" + new URLSearchParams({q, mode: hybrid ? "hybrid" : "keyword"})
}
if (location.pathname === "/") search = catalog(ui)
else if (location.pathname === "/admin") admin(ui)
else product(ui)

let selected = -1, timer, controller
function dismiss() {
  clearTimeout(timer)
  controller?.abort()
  list.classList.remove("open")
  list.replaceChildren()
  selected = -1
  input.removeAttribute("aria-activedescendant")
  input.setAttribute("aria-expanded", "false")
}
input.oninput = () => {
  dismiss()
  const q = input.value.trim()
  $("search-clear-btn").classList.toggle("visible", !!q)
  if (q.length < 2) return
  timer = setTimeout(async () => {
    controller = new AbortController()
    try {
      const data = await request("/api/suggest?q=" + encodeURIComponent(q), {signal: controller.signal})
      if (!data.suggestions.length || document.activeElement !== input || q !== input.value.trim()) return
      list.innerHTML = data.suggestions.map((p, i) => `
        <li id="suggest-${i}" role="option" class="suggest-item" data-url="${link(p)}" aria-selected="false">
          <div><b class="suggest-title">${escape(p.name)}</b>
          <div class="suggest-meta">${escape(p.brand)} · ${escape(p.sku)}</div></div>${money(p.price)}
        </li>`).join("")
      list.classList.add("open")
      input.setAttribute("aria-expanded", "true")
    } catch { /* A failed suggestion must still allow a full search. */ }
  }, 150)
}
list.onpointerdown = event => event.preventDefault()
list.onclick = event => {
  const option = event.target.closest("[data-url]")
  if (option) location.href = option.dataset.url
}
input.onblur = dismiss
input.onkeydown = event => {
  const count = list.children.length
  if (!count) return
  if (event.key === "Escape") { event.preventDefault(); dismiss() }
  if (event.key === "Enter" && selected >= 0) {
    event.preventDefault()
    location.href = list.children[selected].dataset.url
  }
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault()
    const down = event.key === "ArrowDown"
    selected = selected < 0 ? (down ? 0 : count - 1) : (selected + (down ? 1 : -1) + count) % count
    Array.from(list.children).forEach((el, i) => el.ariaSelected = String(selected === i))
    input.setAttribute("aria-activedescendant", list.children[selected].id)
    list.children[selected].scrollIntoView({block: "nearest"})
  }
}
$("global-search-form").onsubmit = event => {
  event.preventDefault()
  dismiss()
  search(input.value.trim(), meaning.ariaPressed === "true")
}
meaning.onclick = () => {
  meaning.ariaPressed = String(meaning.ariaPressed !== "true")
  if (input.value.trim() && location.pathname === "/") $("global-search-form").requestSubmit()
}
$("search-clear-btn").onclick = () => {
  input.value = ""
  input.oninput()
  if (location.pathname === "/") search("", false)
  input.focus()
}

const $ = id => document.getElementById(id)
const docs = 'Apache Cassandra'
let facets = []

function node(tag, text) {
  const element = document.createElement(tag)
  element.textContent = text
  return element
}

function statusText(message, error = false) {
  $('status').textContent = message
  $('status').className = error ? 'error' : ''
}

async function api(path, data) {
  const response = await fetch(path, data && {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
  })
  if (!response.ok) {
    const {detail} = await response.json().catch(() => ({}))
    throw Error(typeof detail === 'string' ? detail : 'Request failed (HTTP ' + response.status + ').')
  }
  return response
}

function options(id, values, label) {
  const choices = [...new Set(values)].sort().map(v => new Option(v, v))
  if (label) choices.unshift(new Option(label, ''))
  $(id).replaceChildren(...choices)
}

function selectCollection() {
  const selected = $('collection').value
  const rows = facets.filter(row => row.collection === selected)
  options('section', rows.map(r => r.section), 'All sections')
  options('kind', rows.map(r => r.kind), 'All kinds')
  $('examples').hidden = selected !== docs || !$('results').hidden
}

async function load(selected = docs) {
  facets = await (await api('/collections')).json()
  const names = facets.map(row => row.collection)
  options('collection', names)
  options('existing', names.filter(name => name !== docs))
  $('collection').value = selected
  selectCollection()
  $('submit').disabled = false
  statusText('')
}

async function connect() {
  try {
    await load()
  } catch (error) {
    statusText(error.message + ' · Retrying…', true)
    setTimeout(connect, 4000)
  }
}

function showTrace(steps) {
  $('steps').replaceChildren()
  for (const {label, cql, bound, count, ms} of steps) {
    const item = node('details', '')
    const title = node('summary', label)
    title.append(' ', node('small', count + (count === 1 ? ' passage' : ' passages') + ' · ' + ms + ' ms'))
    item.append(title, node('pre', cql))
    for (const value of bound) {
      if (Array.isArray(value) && typeof value[0] === 'number') {
        item.append(node('small', 'Embedding (' + value.length + ' floats)'), node('pre', '[' + value.join(', ') + ']'))
      } else {
        const text = typeof value === 'string' ? value : JSON.stringify(value)
        item.append(node('small', 'Bound value'), node('pre', text))
      }
    }
    $('steps').append(item)
  }
  if (steps.some(step => step.count)) $('steps').append(node('p', 'Reciprocal rank fusion adds 1 / (60 + rank) per list. Folio keeps up to five hits and checks for neighbours on the top page.'))
}

function showSources(passages, words) {
  $('sources').hidden = !passages.length
  $('passages').replaceChildren()
  passages.forEach((doc, i) => {
    const item = node('details', '')
    item.id = 'source-' + (i + 1)
    item.className = 'passage'
    item.open = i === 0
    const title = node('summary', '')
    const number = node('span', i + 1)
    number.className = 'number'
    title.append(number, ' ', doc.heading)
    const body = node('p', '')
    for (const token of doc.text.split(/([\p{L}\p{N}_]+)/u)) {
      body.append(words.includes(token.toLowerCase()) ? node('mark', token) : token)
    }
    const origin = node('small', '')
    if (doc.url) {
      const link = node('a', 'Read this section in the Apache Cassandra docs ↗')
      link.href = doc.url
      link.target = '_blank'
      link.rel = 'noopener'
      origin.append(link)
    } else {
      origin.append(doc.source)
    }
    origin.append(' · ' + doc.version + ' · Passage ' + (doc.number + 1))
    item.append(title, node('small', [doc.section, ...doc.path].join(' › ')), body, origin)
    $('passages').append(item)
  })
}

function showAnswer(text) {
  $('answer').replaceChildren()
  for (const token of text.split(/((?<!\S)\[\d+\](?=\s|$))/)) {
    const ref = token.match(/^\[(\d+)\]$/)
    const source = ref && $('source-' + ref[1])
    if (source) {
      const link = node('a', ref[1])
      link.href = '#' + source.id
      link.setAttribute('aria-label', 'Show passage ' + ref[1])
      link.onclick = () => { source.open = true }
      $('answer').append(link)
    } else {
      $('answer').append(token)
    }
  }
}

$('ask').onsubmit = async event => {
  event.preventDefault()
  const data = Object.fromEntries(new FormData($('ask')))
  const controls = [...$('ask').elements, $('add')]
  controls.forEach(el => el.disabled = true)
  $('results').hidden = $('examples').hidden = true
  statusText('Searching by words and meaning…')
  try {
    const response = await api('/ask', data)
    let pending = '', answer = ''
    for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
      pending += chunk
      const lines = pending.split('\n')
      pending = lines.pop()
      for (const line of lines) {
        const item = JSON.parse(line)
        if (item.steps) {
          showTrace(item.steps)
          showSources(item.docs, item.words)
          $('results').hidden = false
          statusText('')
          showAnswer(item.docs.length ? 'Reading the passages…' : 'Nothing found. Try a broader filter.')
        } else if ('sent' in item) {
          const count = $('passages').childElementCount
          $('steps').append(node('p', 'Model input · ' + item.sent + ' of ' + count + ' passages'))
        } else {
          answer = item.replace ?? answer + item.piece
          showAnswer(answer)
        }
      }
    }
  } catch (error) {
    statusText(error.message, true)
  } finally {
    controls.forEach(el => el.disabled = false)
  }
}

$('question').onkeydown = event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault()
    $('ask').requestSubmit()
  }
}
$('ask').onchange = event => {
  if (event.target.tagName === 'SELECT') {
    $('results').hidden = true
    if (event.target === $('collection')) selectCollection()
    $('examples').hidden = $('collection').value !== docs || !!$('section').value || !!$('kind').value
  }
}
for (const button of document.querySelectorAll('.cards button')) {
  button.onclick = () => {
    $('question').value = button.textContent
    $('ask').requestSubmit()
  }
}

$('add').onclick = () => $('dialog').showModal()
$('close').onclick = () => $('dialog').close()
$('file').onchange = async () => {
  const file = $('file').files[0]
  if (!file) return
  $('body').value = ''
  $('filename').value = ''
  try {
    if (file.size > 240000) throw Error('File exceeds 60,000 characters.')
    const text = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer())
    if (text.length > 60000) throw Error('File exceeds 60,000 characters.')
    $('filename').value = file.name
    $('body').value = text
    $('notice').textContent = 'Up to 60,000 characters per document.'
  } catch (error) {
    $('file').value = ''
    $('notice').textContent = error instanceof TypeError ? 'Choose a UTF-8 text file.' : error.message
  }
}
$('upload').onsubmit = async event => {
  event.preventDefault()
  const submit = $('upload').querySelector('.primary')
  submit.disabled = true
  $('notice').textContent = 'Embedding and indexing passages…'
  try {
    const data = Object.fromEntries(new FormData($('upload')))
    const {collection, count} = await (await api('/documents', data)).json()
    $('results').hidden = true
    await load(collection)
    $('question').value = ''
    $('dialog').close()
    $('upload').reset()
    $('notice').textContent = 'Up to 60,000 characters per document.'
    statusText('Added ' + count + (count === 1 ? ' passage.' : ' passages.'))
    $('question').focus()
  } catch (error) {
    $('notice').textContent = error.message
  } finally {
    submit.disabled = false
  }
}
connect()

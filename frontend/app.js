/* Disease Wiki: a small client for the FastAPI JSON endpoints.
   No framework, no inline HTML from the database, and no hard-coded API host. */
'use strict';

const API = '/api/diseases';
const main = document.getElementById('main');
const headerSearch = document.getElementById('header-search');
const headerInput = document.getElementById('header-search-input');
let navigationId = 0;

function el(tag, className = '', content = '') {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content != null && content !== '') node.textContent = String(content);
  return node;
}

function add(parent, ...children) {
  children.forEach(child => parent.append(child));
  return parent;
}

function link(label, href, className = '') {
  const node = el('a', className, label);
  node.href = href;
  return node;
}

function diseaseHref(id) { return `#/disease/${encodeURIComponent(id)}`; }

async function request(path) {
  const res = await fetch(`${API}${path}`, { headers: { Accept: 'application/json' } });
  if (!res.ok) {
    if (res.status === 404) throw new Error('The requested disease was not found.');
    throw new Error('Unable to load information. Check that the backend and database are running.');
  }
  return res.json();
}

function displayError(message) {
  add(main, el('h1', '', 'Something went wrong'), el('p', 'error', message),
      link('← Back to all diseases', '#/browse', 'text-link'));
}

function heading(kicker, title, description) {
  const wrap = el('section');
  if (kicker) wrap.append(el('div', 'eyebrow', kicker));
  wrap.append(el('h1', '', title));
  if (description) wrap.append(el('p', 'lead', description));
  return wrap;
}

function diseaseRow(d, position = null) {
  const node = document.getElementById('disease-row-template').content.firstElementChild.cloneNode(true);
  const href = diseaseHref(d.disease_id);
  node.querySelector('.row-number').textContent = position == null ? '·' : String(position).padStart(2, '0');
  const title = node.querySelector('.row-title');
  title.textContent = d.name;
  title.href = href;
  const description = node.querySelector('.row-desc');
  description.textContent = d.definition || '';
  const metadata = [d.doid];
  if (d.mortality_indicator_count) metadata.push(`${d.mortality_indicator_count} linked mortality indicator${d.mortality_indicator_count === 1 ? '' : 's'}`);
  node.querySelector('.row-meta').textContent = metadata.filter(Boolean).join(' · ');
  const arrow = node.querySelector('.row-arrow');
  arrow.href = href;
  arrow.setAttribute('aria-label', `Read about ${d.name}`);
  return node;
}

async function showHome(ticket) {
  add(main, heading('A simple reference', 'Understand diseases, without the clutter.',
                    'Browse descriptions, symptoms, causes, prevention and available WHO statistics. All information comes from the project dataset.'));
  const section = el('section');
  const sectionHeader = el('div', 'section-header');
  add(sectionHeader, el('h2', '', '10 featured diseases'), link('Browse all diseases →', '#/browse', 'text-link'));
  add(section, sectionHeader, el('p', 'note', 'A curated selection from the database, not a ranking by death count or mortality rate.'));
  const list = el('div', 'disease-list');
  section.append(list);
  main.append(section);
  list.append(el('p', 'loading', 'Loading diseases...'));

  try {
    const data = await request('/top');
    if (ticket !== navigationId) return;
    list.replaceChildren();
    if (!data.items.length) {
      list.append(el('p', 'empty', 'No diseases have been imported yet.'));
      return;
    }
    data.items.forEach((d, i) => list.append(diseaseRow(d, i + 1)));
    const bottom = el('div', 'home-bottom');
    add(bottom, el('p', 'small', 'Looking for something else? Explore the complete A–Z list.'),
        link('View all diseases →', '#/browse', 'text-link'));
    main.append(bottom);
    // One batched Mongo aggregation enriches the homepage when configured.
    // The featured list remains fully usable without MongoDB.
    const ids = data.items.map(item => item.doid).filter(Boolean);
    if (ids.length) {
      const params = new URLSearchParams();
      ids.forEach(doid => params.append('doid', doid));
      request(`/coverage?${params}`).then(coverage => {
        if (ticket !== navigationId || !coverage.available) return;
        data.items.forEach((d, index) => {
          const item = coverage.items?.[d.doid];
          if (!item) return;
          const row = list.children[index];
          if (!row) return;
          const summary = `${formatMeasure(item.valid_observation_count)} WHO observations · ${item.country_count} countries · ${item.first_year}–${item.last_year}`;
          const meta = row.querySelector('.row-meta');
          meta.textContent += ` · ${summary}`;
        });
      }).catch(() => {});
    }
  } catch (err) {
    if (ticket === navigationId) list.replaceChildren(el('p', 'error', err.message));
  }
}

function browseHref({ q = '', letter = '', mortality_only = false, page = 1 }) {
  const qs = new URLSearchParams();
  if (q) qs.set('q', q);
  if (letter) qs.set('letter', letter);
  if (mortality_only) qs.set('mortality_only', 'true');
  if (page > 1) qs.set('page', String(page));
  return `#/browse${qs.size ? '?' + qs.toString() : ''}`;
}

async function showBrowse(ticket, query) {
  const params = new URLSearchParams(query);
  const state = {
    q: (params.get('q') || '').slice(0, 100),
    letter: /^[A-Z]$/i.test(params.get('letter') || '') ? params.get('letter').toUpperCase() : '',
    mortality_only: params.get('mortality_only') === 'true',
    page: Math.max(1, parseInt(params.get('page') || '1', 10) || 1),
  };
  main.append(heading('The complete index', 'All diseases', 'Search by name or browse alphabetically. Select a disease to see its complete reference page.'));
  const form = el('form', 'browse-form');
  const field = el('div', 'field grow');
  const label = el('label', '', 'Disease name');
  label.htmlFor = 'browse-name';
  const input = el('input');
  input.id = 'browse-name';
  input.type = 'search';
  input.name = 'q';
  input.maxLength = 100;
  input.placeholder = 'e.g. malaria, hepatitis, cancer';
  input.value = state.q;
  add(field, label, input);
  const checkLabel = el('label', 'checkbox-label');
  const check = el('input');
  check.type = 'checkbox';
  check.name = 'mortality';
  check.checked = state.mortality_only;
  add(checkLabel, check, el('span', '', 'Has mortality indicator'));
  const submit = el('button', 'button', 'Apply filters');
  submit.type = 'submit';
  add(form, field, checkLabel, submit);
  form.addEventListener('submit', event => {
    event.preventDefault();
    const target = browseHref({ q: input.value.trim(), mortality_only: check.checked });
    if (window.location.hash === target) navigate();
    else window.location.hash = target;
  });
  main.append(form);

  const alphabet = el('nav', 'alphabet');
  alphabet.setAttribute('aria-label', 'Browse diseases by first letter');
  const allLink = link('All', browseHref({ ...state, letter: '', page: 1 }), !state.letter ? 'active' : '');
  alphabet.append(allLink);
  'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('').forEach(letter => {
    const item = link(letter, browseHref({ ...state, letter, page: 1 }), state.letter === letter ? 'active' : '');
    alphabet.append(item);
  });
  main.append(alphabet);

  const count = el('p', 'small', 'Loading diseases...');
  const list = el('div', 'disease-list');
  const pagination = el('div', 'pagination');
  add(main, count, list, pagination);

  const qs = new URLSearchParams({ page: String(state.page), page_size: '20' });
  if (state.q) qs.set('q', state.q);
  if (state.letter) qs.set('letter', state.letter);
  if (state.mortality_only) qs.set('mortality_only', 'true');
  try {
    const [data, filters] = await Promise.all([request(`?${qs}`), request('/filters')]);
    if (ticket !== navigationId) return;
    const available = new Set(filters.letters);
    [...alphabet.querySelectorAll('a')].forEach(a => {
      if (a.textContent.length === 1 && !available.has(a.textContent)) {
        a.classList.add('disabled');
        a.title = 'No diseases start with this letter';
      }
    });
    count.textContent = `${data.total} disease${data.total === 1 ? '' : 's'} found`;
    if (!data.items.length) {
      list.append(el('p', 'empty', 'No matching diseases. Try changing the search or filters.'));
      return;
    }
    data.items.forEach(d => list.append(diseaseRow(d)));
    const status = el('span', 'small', `Page ${data.page} of ${data.pages}`);
    const buttons = el('div', 'pagination-buttons');
    const previous = el('button', '', '← Previous');
    previous.disabled = state.page <= 1;
    previous.onclick = () => window.location.hash = browseHref({ ...state, page: state.page - 1 });
    const next = el('button', '', 'Next →');
    next.disabled = state.page >= data.pages;
    next.onclick = () => window.location.hash = browseHref({ ...state, page: state.page + 1 });
    add(buttons, previous, next);
    add(pagination, status, buttons);
  } catch (err) {
    if (ticket === navigationId) count.textContent = err.message;
  }
}

function textSection(container, name, value) {
  if (!value || !String(value).trim()) return;
  const section = el('section', 'detail-section');
  add(section, el('h2', '', name), el('p', '', value));
  container.append(section);
}

function listSection(container, name, values) {
  if (!values?.length) return;
  const section = el('section', 'detail-section');
  section.append(el('h2', '', name));
  const list = el('ul', 'item-list');
  values.forEach(value => list.append(el('li', '', typeof value === 'string' ? value : `${value.name}${value.description ? ' — ' + value.description : ''}`)));
  section.append(list);
  container.append(section);
}

function cleanHttpUrl(value) {
  try { const url = new URL(value); return ['https:', 'http:'].includes(url.protocol) ? url.href : null; }
  catch { return null; }
}

function fact(dl, label, value, url) {
  if (!value) return;
  const row = el('div', 'fact');
  const dt = el('dt', '', label);
  const dd = el('dd');
  dd.append(url ? link(value, url) : el('span', '', value));
  add(row, dt, dd);
  dl.append(row);
}

function formatMeasure(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return new Intl.NumberFormat('en-SG', { maximumFractionDigits: 2 }).format(value);
}

function smallTrend(points, indicatorName, location) {
  const clean = points.filter(p => !p.ambiguous && Number.isFinite(p.value) && Number.isFinite(p.year));
  if (clean.length < 2) return el('p', 'muted', 'Not enough unique observations to draw a trend.');
  const width = 620, height = 170, left = 12, right = 12, top = 18, bottom = 28;
  const lowYear = Math.min(...points.map(p => p.year));
  const highYear = Math.max(...points.map(p => p.year));
  const lowValue = Math.min(...clean.map(p => p.value));
  const highValue = Math.max(...clean.map(p => p.value));
  const x = year => left + ((year - lowYear) / Math.max(1, highYear - lowYear)) * (width - left - right);
  const y = value => top + (highValue === lowValue ? 0.5 : (highValue - value) / (highValue - lowValue)) * (height - top - bottom);
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', `0 0 ${width} ${height}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', `${indicatorName} in ${location} from ${lowYear} to ${highYear}`);
  svg.classList.add('trend-svg');
  const draw = (type, attributes, text) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', type);
    Object.entries(attributes).forEach(([key, value]) => node.setAttribute(key, String(value)));
    if (text !== undefined) node.textContent = text;
    svg.appendChild(node);
    return node;
  };
  draw('line', { x1: left, y1: height - bottom + 3, x2: width - right, y2: height - bottom + 3, stroke: '#ddd' });
  // Missing/ambiguous years are gaps, not observations with value zero.
  let path = '';
  let continuous = false;
  points.forEach(point => {
    if (point.ambiguous || !Number.isFinite(point.value)) { continuous = false; return; }
    path += `${continuous ? ' L' : ' M'}${x(point.year).toFixed(2)},${y(point.value).toFixed(2)}`;
    continuous = true;
  });
  draw('path', { d: path, stroke: '#262626', 'stroke-width': 2, fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round' });
  clean.forEach(point => draw('circle', { cx: x(point.year), cy: y(point.value), r: 2.3, fill: '#262626' }));
  draw('text', { x: left, y: height - 6, fill: '#666', 'font-size': 11 }, String(lowYear));
  draw('text', { x: width - right, y: height - 6, fill: '#666', 'font-size': 11, 'text-anchor': 'end' }, String(highYear));
  draw('text', { x: left, y: 11, fill: '#666', 'font-size': 11 }, `High: ${formatMeasure(highValue)}`);
  draw('text', { x: width - right, y: height - bottom - 7, fill: '#666', 'font-size': 11, 'text-anchor': 'end' }, `Low: ${formatMeasure(lowValue)}`);
  return svg;
}

async function mongoSection(container, disease, ticket) {
  const section = el('section', 'detail-section');
  add(section, el('h2', '', 'Statistics and data coverage'),
      el('p', 'note', 'Statistical observations from the imported WHO dataset. Counts, rates and percentages use different units and must not be compared directly.'));
  const body = el('div', 'loading', 'Checking available WHO statistics...');
  section.append(body);
  container.append(section);

  let metadata;
  try {
    metadata = await request(`/${disease.disease_id}/metadata`);
  } catch (error) {
    if (ticket === navigationId) body.replaceChildren(el('p', 'muted', 'The WHO statistics service is currently unavailable. Disease descriptions remain accessible.'));
    return;
  }
  if (ticket !== navigationId) return;
  if (!metadata.available) {
    body.replaceChildren(el('p', 'muted', 'MongoDB is not connected. Import the WHO observations and configure MONGODB_URI to show statistical summaries.'));
    return;
  }
  if (!metadata.has_data) {
    body.replaceChildren(el('p', 'muted', 'No usable statistical observations are available for this disease.'));
    return;
  }

  const coverage = el('dl', 'coverage-grid');
  [
    ['Usable observations', formatMeasure(metadata.valid_observation_count)],
    ['Countries', formatMeasure(metadata.country_count)],
    ['Year range', `${metadata.first_year}–${metadata.last_year}`],
    ['Indicators', formatMeasure(metadata.indicator_count)],
  ].forEach(([label, value]) => {
    const wrapper = el('div', 'coverage-fact');
    add(wrapper, el('dt', '', label), el('dd', '', value));
    coverage.append(wrapper);
  });
  body.replaceChildren(coverage);
  if (metadata.excluded_observation_count) {
    body.append(el('p', 'note', `${formatMeasure(metadata.excluded_observation_count)} imported observations were excluded because their measurements were missing or invalid.`));
  }

  if (!metadata.indicators?.length || !Object.keys(metadata.locations || {}).length) return;
  const form = el('form', 'data-controls');
  const field = (label, id) => {
    const wrapper = el('div', 'field');
    const labelNode = el('label', '', label);
    labelNode.htmlFor = id;
    const select = el('select');
    select.id = id;
    add(wrapper, labelNode, select);
    form.append(wrapper);
    return select;
  };
  const indicatorSelect = field('WHO indicator', 'mongo-indicator');
  metadata.indicators.forEach(item => {
    const option = el('option', '', item.name || item.code);
    option.value = item.code;
    indicatorSelect.append(option);
  });
  const scopeSelect = field('Geographical scope', 'mongo-scope');
  const scopes = ['GLOBAL', 'COUNTRY', 'REGION'].filter(type => metadata.locations[type]?.length);
  scopes.forEach(type => {
    const option = el('option', '', type === 'GLOBAL' ? 'Global' : type === 'COUNTRY' ? 'Country' : 'Region');
    option.value = type;
    scopeSelect.append(option);
  });
  const placeSelect = field('Location code', 'mongo-location');
  const updatePlaces = () => {
    placeSelect.replaceChildren();
    (metadata.locations[scopeSelect.value] || []).forEach(code => {
      const option = el('option', '', code === 'GLOBAL' ? 'Worldwide' : code);
      option.value = code;
      placeSelect.append(option);
    });
  };
  updatePlaces();
  scopeSelect.addEventListener('change', updatePlaces);

  const yearWrapper = el('div', 'field');
  const yearLabel = el('label', '', 'Year (optional)');
  yearLabel.htmlFor = 'mongo-year';
  const yearInput = el('input');
  yearInput.id = 'mongo-year';
  yearInput.type = 'number';
  yearInput.min = String(metadata.first_year);
  yearInput.max = String(metadata.last_year);
  yearInput.placeholder = 'Latest available';
  add(yearWrapper, yearLabel, yearInput);
  form.append(yearWrapper);
  const button = el('button', 'button', 'View statistics');
  button.type = 'submit';
  form.append(button);
  body.append(form);
  const output = el('div', 'stat-output');
  body.append(output);

  let refreshId = 0;
  const refresh = async () => {
    if (!indicatorSelect.value || !placeSelect.value) return;
    const ownRefresh = ++refreshId;
    output.replaceChildren(el('p', 'loading', 'Loading statistics...'));
    const args = new URLSearchParams({ indicator_code: indicatorSelect.value,
      location_type: scopeSelect.value, location: placeSelect.value });
    const statArgs = new URLSearchParams(args);
    statArgs.set('limit', '15');
    if (yearInput.value) statArgs.set('year', yearInput.value);
    try {
      const [stats, trends] = await Promise.all([
        request(`/${disease.disease_id}/statistics?${statArgs}`),
        request(`/${disease.disease_id}/trends?${args}`),
      ]);
      if (ticket !== navigationId || ownRefresh !== refreshId) return;
      output.replaceChildren();
      const selected = metadata.indicators.find(item => item.code === indicatorSelect.value);
      const headingText = selected?.name || indicatorSelect.value;
      const trendBlock = el('div', 'trend-block');
      add(trendBlock, el('h3', '', 'Historical trend'),
          smallTrend(trends.points || [], headingText, placeSelect.value));
      const ambiguous = (trends.points || []).filter(p => p.ambiguous).length;
      if (ambiguous) trendBlock.append(el('p', 'note', `${ambiguous} year(s) have repeated observations and are omitted from the trend line.`));
      output.append(trendBlock);
      output.append(el('h3', '', 'Available measurements'));
      if (!stats.items?.length) {
        output.append(el('p', 'muted', 'No measurements match your chosen year or location.'));
        return;
      }
      const wrap = el('div', 'table-wrap');
      const table = el('table', 'data-table');
      const head = el('thead');
      const headingRow = el('tr');
      ['Year', 'Value', 'Low estimate', 'High estimate'].forEach(text => headingRow.append(el('th', '', text)));
      head.append(headingRow);
      table.append(head);
      const tbody = el('tbody');
      stats.items.forEach(item => {
        const row = el('tr');
        [item.year, item.ambiguous ? `Ambiguous (${item.record_count} records)` : formatMeasure(item.value),
         formatMeasure(item.low), formatMeasure(item.high)]
          .forEach(value => row.append(el('td', '', value)));
        tbody.append(row);
      });
      table.append(tbody);
      wrap.append(table);
      output.append(wrap);
      output.append(el('p', 'note', 'Values retain the units indicated in the WHO indicator name. Estimates are not added or averaged across places. Repeated measurement keys are flagged as ambiguous.'));
    } catch (error) {
      if (ticket === navigationId && ownRefresh === refreshId) {
        output.replaceChildren(el('p', 'muted', 'The statistical measurements could not be loaded. Please retry.'));
      }
    }
  };
  form.addEventListener('submit', event => { event.preventDefault(); refresh(); });
  await refresh();
}

async function showDisease(ticket, diseaseId) {
  main.append(el('p', 'loading', 'Loading disease information...'));
  try {
    const d = await request(`/${diseaseId}`);
    if (ticket !== navigationId) return;
    main.replaceChildren();
    document.title = `${d.name} · Disease Wiki`;
    const breadcrumb = el('div', 'breadcrumb');
    add(breadcrumb, link('All diseases', '#/browse'), el('span', '', ` / ${d.name}`));
    const pageHeading = el('div', 'page-heading');
    add(pageHeading, el('div', 'eyebrow', 'Disease overview'), el('h1', '', d.name), el('div', 'doid', d.doid));
    const grid = el('div', 'detail-grid');
    const content = el('div');
    const sidebar = el('aside', 'detail-aside');
    sidebar.setAttribute('aria-label', 'Disease reference details');
    sidebar.append(el('h2', '', 'At a glance'));
    const facts = el('dl', 'facts');
    fact(facts, 'Disease ontology ID', d.doid);
    fact(facts, 'Source', d.information.source, cleanHttpUrl(d.information.source_url));
    fact(facts, 'Related WHO indicators', String(d.indicators.length));
    sidebar.append(facts);

    textSection(content, 'Definition', d.information.definition);
    textSection(content, 'Causes', d.information.cause);
    listSection(content, 'Symptoms', d.symptoms);
    textSection(content, 'Diagnosis', d.information.diagnosis);
    textSection(content, 'Treatment', d.information.treatment);
    listSection(content, 'Related treatments', d.treatments);
    textSection(content, 'Prevention', d.information.prevention);
    listSection(content, 'Transmission', d.transmission);
    if (!content.children.length) content.append(el('p', 'muted', 'Detailed descriptions are not available for this disease yet.'));

    const indicatorBlock = el('section', 'detail-section');
    indicatorBlock.append(el('h2', '', 'Linked WHO indicators'));
    if (d.indicators.length) {
      const ul = el('ul', 'indicator-list');
      d.indicators.forEach(entry => {
        const li = el('li');
        add(li, el('span', '', entry.indicator_name),
            el('span', 'indicator-code', `${entry.relationship || 'Uncategorised'} · ${entry.indicator_code}`));
        ul.append(li);
      });
      indicatorBlock.append(ul);
    } else {
      indicatorBlock.append(el('p', 'muted', 'No WHO indicator mapping has been recorded.'));
    }
    const mongoSlot = el('div');
    content.append(mongoSlot, indicatorBlock);
    add(grid, content, sidebar);
    add(main, breadcrumb, pageHeading, grid);
    await mongoSection(mongoSlot, d, ticket);
  } catch (err) {
    if (ticket !== navigationId) return;
    main.replaceChildren();
    displayError(err.message);
  }
}

function navigate() {
  const ticket = ++navigationId;
  document.title = 'Disease Wiki';
  main.replaceChildren();
  const fragment = window.location.hash.replace(/^#\/?/, '');
  const [rawPath, rawQuery = ''] = fragment.split('?');
  const path = rawPath.replace(/^\/+/, '');
  document.getElementById('nav-home').classList.toggle('active', !path);
  document.getElementById('nav-browse').classList.toggle('active', path === 'browse');
  if (!path) showHome(ticket);
  else if (path === 'browse') showBrowse(ticket, rawQuery);
  else if (/^disease\/\d+$/.test(path)) showDisease(ticket, path.split('/')[1]);
  else displayError('This page does not exist.');
  window.scrollTo(0, 0);
}

headerSearch.addEventListener('submit', e => {
  e.preventDefault();
  const href = browseHref({ q: headerInput.value.trim() });
  if (window.location.hash === href) navigate();
  else window.location.hash = href;
});
window.addEventListener('hashchange', navigate);
navigate();

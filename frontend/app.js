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

function observationValue(value) {
  if (value === null || value === undefined || typeof value === 'object') return '—';
  if (typeof value === 'number' && !Number.isFinite(value)) return '—';
  return String(value);
}

async function observationSection(container, disease, ticket) {
  const section = el('section', 'detail-section');
  add(section, el('h2', '', 'WHO observations'),
      el('p', 'note', 'Values are taken from the imported WHO dataset. Rates, counts and percentages are not directly comparable.'));
  const holder = el('div', 'loading', 'Checking statistics availability...');
  section.append(holder);
  container.append(section);

  const load = async filters => {
    const query = new URLSearchParams({ limit: '15', ...filters });
    try {
      const result = await request(`/${disease.disease_id}/observations?${query}`);
      if (ticket !== navigationId) return;
      if (!result.available) {
        holder.replaceChildren(el('p', 'muted', 'WHO observations are not connected on this server. Indicator definitions are still listed below.'));
        return;
      }
      if (!result.items.length) {
        holder.replaceChildren(el('p', 'muted', 'No observations match the selected filters.'));
        return;
      }
      const wrap = el('div', 'table-wrap');
      const table = el('table', 'data-table');
      const thead = el('thead');
      const trHead = el('tr');
      ['Indicator', 'Location', 'Year', 'Value'].forEach(head => trHead.append(el('th', '', head)));
      thead.append(trHead);
      table.append(thead);
      const tbody = el('tbody');
      result.items.forEach(item => {
        const row = el('tr');
        [item.indicator_name, item.location, item.year, observationValue(item.value)].forEach(value => row.append(el('td', '', value ?? '—')));
        tbody.append(row);
      });
      table.append(tbody);
      wrap.append(table);
      holder.replaceChildren(wrap);
    } catch (err) {
      if (ticket === navigationId) holder.replaceChildren(el('p', 'error', err.message));
    }
  };

  // The service works without MongoDB, so the first request determines whether
  // observation filter controls would be useful.
  const initial = await request(`/${disease.disease_id}/observations?limit=15`).catch(() => null);
  if (ticket !== navigationId) return;
  if (!initial?.available) {
    holder.replaceChildren(el('p', 'muted', 'WHO observations are not connected on this server. The linked indicators are still listed below.'));
    return;
  }

  const controls = el('form', 'data-controls');
  const indicatorField = el('div', 'field');
  const indicatorLabel = el('label', '', 'Indicator');
  indicatorLabel.htmlFor = 'obs-indicator';
  const indicator = el('select');
  indicator.id = 'obs-indicator';
  const defaultOption = el('option', '', 'All indicators');
  defaultOption.value = '';
  indicator.append(defaultOption);
  disease.indicators.forEach(item => {
    const option = el('option', '', item.indicator_name);
    option.value = item.indicator_code;
    indicator.append(option);
  });
  add(indicatorField, indicatorLabel, indicator);
  const locationField = el('div', 'field');
  const locationLabel = el('label', '', 'Location code');
  locationLabel.htmlFor = 'obs-location';
  const location = el('input');
  location.id = 'obs-location';
  location.placeholder = 'e.g. SGP';
  location.maxLength = 30;
  add(locationField, locationLabel, location);
  const yearField = el('div', 'field');
  const yearLabel = el('label', '', 'Year');
  yearLabel.htmlFor = 'obs-year';
  const year = el('input');
  year.id = 'obs-year';
  year.type = 'number';
  year.min = 1900;
  year.max = 2100;
  year.placeholder = 'All years';
  add(yearField, yearLabel, year);
  const submit = el('button', 'button', 'Filter data');
  submit.type = 'submit';
  controls.append(indicatorField, locationField, yearField, submit);
  controls.addEventListener('submit', event => {
    event.preventDefault();
    const options = {};
    if (indicator.value) options.indicator_code = indicator.value;
    if (location.value.trim()) options.location = location.value.trim().toUpperCase();
    if (year.value) options.year = year.value;
    holder.textContent = 'Loading data...';
    load(options);
  });
  section.insertBefore(controls, holder);
  await load({});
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
    content.append(indicatorBlock);
    add(grid, content, sidebar);
    add(main, breadcrumb, pageHeading, grid);
    await observationSection(content, d, ticket);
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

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

async function request(path, options = {}) {
  const res = await fetch(`${API}${path}`, {
    ...options, headers: { Accept: 'application/json', ...options.headers },
  });
  if (!res.ok) {
    const error = await res.json().catch(() => ({}));
    if (typeof error.detail === 'string') throw new Error(error.detail);
    if (Array.isArray(error.detail)) {
      throw new Error(error.detail.map(item => `${(item.loc || []).slice(1).join('.') || 'Request'}: ${item.msg}`).join(' '));
    }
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

async function showPendingCleanup(ticket) {
  const section = el('section');
  main.append(section);
  try {
    const data = await request('/pending-cleanup');
    if (ticket !== navigationId) return;
    if (!data.items.length) { section.remove(); return; }
    add(section, el('h2', '', 'Pending statistics cleanup'));
    const list = el('div');
    section.append(list);
    data.items.forEach(item => {
      const row = el('div');
      const status = el('p', 'small', `${item.doid}: the disease was deleted, but its statistics still need cleanup.`);
      const retry = el('button', 'outline-button', 'Retry statistics cleanup');
      retry.type = 'button';
      add(row, status, retry);
      list.append(row);
      retry.onclick = async () => {
        retry.disabled = true;
        try {
          const result = await request(`/${item.disease_id}?${new URLSearchParams({ doid: item.doid })}`, { method: 'DELETE' });
          if (ticket !== navigationId) return;
          status.textContent = result.message;
          if (!result.cleanup_pending) {
            row.remove();
            if (!list.children.length) section.remove();
          }
        } catch (error) {
          if (ticket === navigationId) status.textContent = error.message;
        } finally { retry.disabled = false; }
      };
    });
  } catch (error) {
    if (ticket === navigationId) section.append(el('p', 'small error', `Unable to load pending cleanup: ${error.message}`));
  }
}

async function showHome(ticket) {
  add(main, heading('A simple reference', 'Understand diseases, without the clutter.',
                    'Browse disease information and available WHO statistics. Search the catalogue to find and add more diseases.'));
  showPendingCleanup(ticket);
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

function importPanel(query) {
  const panel = el('details', 'import-panel');
  add(panel, el('summary', '', 'Find and add a disease'),
      el('p', 'small', 'Review a Disease Ontology match before importing it. WHO statistics appear only when they exist in the prepared dataset.'));
  const find = el('button', 'outline-button', query ? `Find “${query}” in Disease Ontology` : 'Enter a disease name in the search above first');
  find.type = 'button';
  find.disabled = query.length < 2;
  const label = el('label', 'checkbox-label');
  const medline = el('input');
  medline.type = 'checkbox';
  medline.checked = true;
  add(label, medline, el('span', '', 'Include MedlinePlus sections when the topic title matches'));
  const output = el('div');
  add(panel, find, label, output);
  find.onclick = async () => {
    find.disabled = true;
    output.replaceChildren(el('p', 'small', 'Searching Disease Ontology...'));
    try {
      const data = await request(`/discover?${new URLSearchParams({ q: query })}`);
      output.replaceChildren();
      if (!data.items.length) output.append(el('p', 'small', 'No matching disease was found. Try another name in the search above.'));
      data.items.forEach(item => {
        const card = el('article', 'detail-section');
        add(card, el('h3', '', `${item.name} · ${item.doid}`), el('p', '', item.definition || 'No definition is available.'),
            link('View source', item.source_url, 'text-link'));
        if (item.disease_id) {
          card.append(link('Already imported — view disease →', diseaseHref(item.disease_id), 'text-link import-link'));
        } else {
          const button = el('button', 'outline-button', 'Import this disease');
          button.type = 'button';
          const status = el('p', 'small');
          status.setAttribute('role', 'status');
          add(card, button, status);
          button.onclick = async () => {
            button.disabled = true;
            status.textContent = 'Importing reference information...';
            try {
              const result = await request('/import', { method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ doid: item.doid, include_medline: medline.checked }) });
              status.textContent = [result.created ? 'Disease added.' : 'Disease already exists.', ...result.notes].join(' ');
              button.replaceWith(link('View disease →', diseaseHref(result.disease_id), 'text-link import-link'));
            } catch (error) {
              status.textContent = error.message;
              button.disabled = false;
            }
          };
        }
        output.append(card);
      });
    } catch (error) {
      output.replaceChildren(el('p', 'error', error.message));
    } finally {
      find.disabled = false;
    }
  };
  return panel;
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
  showPendingCleanup(ticket);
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
  add(main, form, importPanel(state.q.trim()));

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

function textSection(container, name, value, source) {
  if (!value || !String(value).trim()) return;
  const section = el('section', 'detail-section');
  add(section, el('h2', '', name), el('p', '', value));
  if (source) section.append(el('p', 'small', `Source: ${source}`));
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
  if (value !== 0 && Math.abs(value) < 0.01) return value.toPrecision(3);
  return new Intl.NumberFormat('en-SG', { maximumFractionDigits: 2 }).format(value);
}

function measurementTable(items) {
  const wrap = el('div', 'table-wrap');
  const table = el('table', 'data-table');
  const head = el('thead');
  const headings = el('tr');
  ['Year', 'Value', 'Low estimate', 'High estimate'].forEach(text => headings.append(el('th', '', text)));
  head.append(headings);
  const body = el('tbody');
  items.forEach(item => {
    const row = el('tr');
    [item.year, item.ambiguous ? `Ambiguous (${item.record_count} records)` : formatMeasure(item.value),
     formatMeasure(item.low), formatMeasure(item.high)].forEach(value => row.append(el('td', '', value)));
    body.append(row);
  });
  add(table, head, body);
  wrap.append(table);
  return wrap;
}

async function mongoSection(container, disease, ticket) {
  const section = el('section', 'detail-section');
  add(section, el('h2', '', 'Statistics and data coverage'),
      el('p', 'note', 'Statistical observations from the imported WHO dataset. Counts, rates and percentages use different units and must not be compared directly.'));
  const body = el('div', 'loading', 'Checking available WHO statistics...');
  section.append(body);
  container.append(section);

  const importButton = el('button', 'outline-button', 'Download and import WHO statistics');
  importButton.type = 'button';
  importButton.disabled = true;
  const status = el('p', 'small');
  status.setAttribute('role', 'status');
  section.insertBefore(importButton, body);
  section.insertBefore(status, body);
  const findPanel = el('details', 'import-panel');
  add(findPanel, el('summary', '', 'Find a WHO indicator'),
      el('p', 'small', 'Search the official WHO catalogue. Check the disease, population and measurement before linking an indicator to this page.'));
  const findForm = el('form', 'browse-form');
  const findInput = el('input');
  findInput.type = 'search';
  findInput.value = disease.name;
  findInput.minLength = 2;
  findInput.maxLength = 100;
  findInput.required = true;
  findInput.setAttribute('aria-label', 'Search WHO indicators by disease or indicator code');
  const findButton = el('button', 'outline-button', 'Search WHO');
  findButton.type = 'submit';
  add(findForm, findInput, findButton);
  const matches = el('div');
  add(findPanel, findForm, matches);
  section.insertBefore(findPanel, body);
  let importing = false;
  const runImport = async indicatorCode => {
    if (importing) return;
    importing = true;
    importButton.disabled = true;
    matches.querySelectorAll('button').forEach(button => button.disabled = true);
    status.textContent = 'Downloading observations from WHO, then importing them. Large indicators may take a few minutes...';
    try {
      const options = { method: 'POST' };
      if (indicatorCode) {
        options.headers = { 'Content-Type': 'application/json' };
        options.body = JSON.stringify({ indicator_code: indicatorCode });
      }
      const result = await request(`/${disease.disease_id}/import-statistics`, options);
      if (ticket !== navigationId) return;
      status.textContent = `${result.downloaded} observations downloaded from WHO. ${result.inserted} added; ${result.existing} already present (${result.updated} refreshed). ${result.usable} usable observations across ${result.indicators} indicators.`;
      if (result.skipped) status.textContent += ` ${result.skipped} source rows skipped because their year or location is unsupported.`;
      const refresh = link('Refresh disease details', diseaseHref(disease.disease_id), 'text-link');
      refresh.onclick = event => { event.preventDefault(); navigate(); };
      status.append(document.createTextNode(' '), refresh);
      await renderMongoData(body, disease, ticket);
    } catch (error) {
      if (ticket === navigationId) {
        status.textContent = error.message;
        findPanel.open = true;
      }
    } finally {
      importing = false;
      importButton.disabled = false;
      matches.querySelectorAll('button').forEach(button => button.disabled = false);
    }
  };
  importButton.onclick = () => runImport();
  findForm.onsubmit = async event => {
    event.preventDefault();
    findButton.disabled = true;
    matches.replaceChildren(el('p', 'small', 'Searching WHO indicators...'));
    try {
      const result = await request(`/${disease.disease_id}/who-indicators?${new URLSearchParams({ q: findInput.value.trim() })}`);
      if (ticket !== navigationId) return;
      matches.replaceChildren(el('p', 'small', result.total
        ? `${result.total} WHO indicators found. Showing up to 30; refine the search if needed.`
        : 'No WHO indicators matched. Try a broader disease name. WHO may not publish an indicator for every disease.'));
      result.items.forEach(item => {
        const card = el('article', 'detail-section');
        const choose = el('button', 'outline-button', 'Download and import');
        choose.type = 'button';
        choose.disabled = importing;
        choose.onclick = () => runImport(item.indicator_code);
        add(card, el('h3', '', item.indicator_name), el('p', 'indicator-code', item.indicator_code),
            link('View WHO source', item.source_url, 'text-link'), choose);
        matches.append(card);
      });
    } catch (error) {
      if (ticket === navigationId) matches.replaceChildren(el('p', 'error', error.message));
    } finally {
      findButton.disabled = false;
    }
  };
  await renderMongoData(body, disease, ticket);
  importButton.disabled = false;
}

async function renderMongoData(body, disease, ticket) {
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
  const scopes = Object.keys(metadata.locations).sort((a, b) => {
    const priority = type => ({ GLOBAL: 0, COUNTRY: 1, REGION: 2 }[type] ?? 3);
    return priority(a) - priority(b) || a.localeCompare(b);
  });
  scopes.forEach(type => {
    const option = el('option', '', ({ GLOBAL: 'Global', COUNTRY: 'Country', REGION: 'Region',
      WORLDBANKINCOMEGROUP: 'World Bank income group', UNSDGREGION: 'UN SDG region' })[type] || type);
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
      const history = el('details', 'trend-block');
      add(history, el('summary', '', 'Historical measurements'), measurementTable(trends.points || []));
      output.append(history);
      output.append(el('h3', '', 'Available measurements'));
      if (!stats.items?.length) {
        output.append(el('p', 'muted', 'No measurements match your chosen year or location.'));
        return;
      }
      output.append(measurementTable(stats.items));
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

function diseaseActions(disease, ticket) {
  const section = el('section', 'disease-management');
  section.setAttribute('aria-label', 'Manage this disease');
  const actions = el('div', 'action-buttons');
  const edit = el('button', 'outline-button', 'Edit disease');
  const remove = el('button', 'outline-button danger-button', 'Delete disease');
  edit.type = remove.type = 'button';
  add(actions, edit, remove);
  const editor = el('div');
  const confirmation = el('section', 'delete-panel');
  confirmation.hidden = true;
  const deleteTitle = el('h2', '', `Delete ${disease.name}?`);
  deleteTitle.id = 'delete-disease-title';
  confirmation.setAttribute('aria-labelledby', deleteTitle.id);
  add(confirmation, deleteTitle, el('p', 'small', 'This permanently removes this disease, its reference content, symptom and transmission links, WHO indicator links, and its imported statistics.'));
  const confirm = el('button', 'button danger-button', 'Confirm deletion');
  const cancelDelete = el('button', 'outline-button', 'Cancel');
  confirm.type = cancelDelete.type = 'button';
  const deleteStatus = el('p', 'small');
  deleteStatus.setAttribute('role', 'status');
  add(confirmation, add(el('div', 'action-buttons'), confirm, cancelDelete), deleteStatus);
  add(section, actions, editor, confirmation);

  const restorePage = async notice => {
    const nextTicket = ++navigationId;
    main.replaceChildren();
    await showDisease(nextTicket, disease.disease_id, notice);
  };
  edit.onclick = () => {
    confirmation.hidden = true;
    editor.replaceChildren();
    const form = el('form', 'disease-editor');
    add(form, el('h2', '', 'Edit disease'),
        el('p', 'small', `Changes are local to this wiki. Edited reference sections are labelled “Edited locally”. The disease identity remains ${disease.doid}.`));
    const fields = el('fieldset');
    const inputs = {};
    const field = (key, label, value, multiline = false) => {
      const wrapper = el('div', 'field');
      const title = el('label', '', label);
      title.htmlFor = `edit-${key}`;
      const input = el(multiline ? 'textarea' : 'input');
      input.id = title.htmlFor;
      input.name = key;
      input.value = value || '';
      input.maxLength = multiline ? 30000 : 255;
      if (multiline) input.rows = key === 'symptoms' || key === 'transmission' ? 4 : 5;
      else { input.type = 'text'; input.required = true; }
      inputs[key] = input;
      add(wrapper, title, input);
      fields.append(wrapper);
    };
    field('name', 'Disease name', disease.name);
    [['definition', 'Definition'], ['cause', 'Causes'], ['diagnosis', 'Diagnosis'],
     ['treatment', 'Treatment'], ['prevention', 'Prevention']].forEach(([key, label]) =>
      field(key, label, disease.information[key], true));
    field('symptoms', 'Symptoms (one per line; leave blank to remove all)', disease.symptoms.join('\n'), true);
    field('transmission', 'Transmission methods (one per line; leave blank to remove all)',
          disease.transmission.map(item => item.name).join('\n'), true);
    const save = el('button', 'button', 'Save changes');
    const cancel = el('button', 'outline-button', 'Cancel');
    save.type = 'submit';
    cancel.type = 'button';
    cancel.onclick = () => { editor.replaceChildren(); edit.disabled = false; remove.disabled = false; edit.focus(); };
    const status = el('p', 'small');
    status.setAttribute('role', 'status');
    add(fields, add(el('div', 'action-buttons'), save, cancel));
    add(form, fields, status);
    editor.append(form);
    edit.disabled = true;
    remove.disabled = true;
    inputs.name.focus();
    form.onsubmit = async event => {
      event.preventDefault();
      const payload = {};
      if (inputs.name.value.trim() !== disease.name) payload.name = inputs.name.value.trim();
      ['definition', 'cause', 'diagnosis', 'treatment', 'prevention'].forEach(key => {
        const value = inputs[key].value.trim() || null;
        if (value !== (disease.information[key] || null)) payload[key] = value;
      });
      ['symptoms', 'transmission'].forEach(key => {
        const values = inputs[key].value.split('\n').map(value => value.trim()).filter(Boolean);
        const previous = key === 'symptoms' ? disease.symptoms : disease.transmission.map(item => item.name);
        if (JSON.stringify(values) !== JSON.stringify(previous)) payload[key] = values;
      });
      if (!Object.keys(payload).length) { status.textContent = 'No changes to save.'; return; }
      fields.disabled = true;
      status.textContent = 'Saving changes...';
      try {
        await request(`/${disease.disease_id}`, { method: 'PATCH',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        if (ticket === navigationId) await restorePage('Changes saved.');
      } catch (error) {
        if (ticket === navigationId) status.textContent = error.message;
      } finally {
        fields.disabled = false;
      }
    };
  };
  remove.onclick = () => { confirmation.hidden = false; deleteStatus.textContent = ''; confirm.focus(); };
  cancelDelete.onclick = () => { confirmation.hidden = true; remove.focus(); };
  confirm.onclick = async () => {
    confirm.disabled = cancelDelete.disabled = edit.disabled = remove.disabled = true;
    deleteStatus.textContent = 'Deleting disease and linked records...';
    try {
      const result = await request(`/${disease.disease_id}?${new URLSearchParams({ doid: disease.doid })}`, { method: 'DELETE' });
      if (ticket !== navigationId) return;
      const notice = el('section', 'delete-result');
      const message = el('p', 'small', result.message);
      add(notice, el('h1', '', `${disease.name} deleted`), message,
          link('Back to all diseases', '#/browse', 'text-link'));
      main.replaceChildren(notice);
      document.title = 'Disease deleted · Disease Wiki';
      if (result.cleanup_pending) {
        const retry = el('button', 'outline-button', 'Retry statistics cleanup');
        retry.type = 'button';
        notice.append(retry);
        retry.onclick = async () => {
          retry.disabled = true;
          try {
            const retried = await request(`/${disease.disease_id}?${new URLSearchParams({ doid: disease.doid })}`, { method: 'DELETE' });
            if (ticket !== navigationId) return;
            message.textContent = retried.message;
            if (!retried.cleanup_pending) retry.remove();
          } catch (error) {
            if (ticket === navigationId) message.textContent = error.message;
          } finally { retry.disabled = false; }
        };
      }
    } catch (error) {
      if (ticket === navigationId) deleteStatus.textContent = error.message;
    } finally {
      confirm.disabled = cancelDelete.disabled = edit.disabled = remove.disabled = false;
    }
  };
  return section;
}

function indicatorRow(disease, entry, ticket, cleanupPending = false) {
  const row = el('li');
  add(row, el('span', '', entry.indicator_name || entry.indicator_code),
      el('span', 'indicator-code', `${entry.relationship || 'Uncategorised'} · ${entry.indicator_code}`));
  const remove = el('button', 'outline-button indicator-delete', cleanupPending ? 'Retry statistics cleanup' : 'Delete indicator');
  remove.type = 'button';
  remove.setAttribute('aria-label', `${cleanupPending ? 'Retry cleanup for' : 'Delete'} ${entry.indicator_code}`);
  const confirmation = el('div', 'indicator-confirmation');
  confirmation.hidden = true;
  const confirm = el('button', 'button', 'Confirm deletion');
  const cancel = el('button', 'outline-button', 'Cancel');
  confirm.type = cancel.type = 'button';
  add(confirmation, el('p', 'small', `Delete ${entry.indicator_code} and its imported statistics from ${disease.name}? Other diseases using this indicator will keep their data.`),
      add(el('div', 'action-buttons'), confirm, cancel));
  const status = el('p', 'small indicator-delete-status', cleanupPending ? 'This indicator was removed, but its statistics still need cleanup.' : '');
  status.setAttribute('role', 'status');
  add(row, remove, confirmation, status);
  const runDelete = async () => {
    remove.disabled = confirm.disabled = cancel.disabled = true;
    status.textContent = cleanupPending ? 'Retrying statistics cleanup...' : 'Deleting indicator and statistics...';
    try {
      const result = await request(`/${disease.disease_id}/indicators/${encodeURIComponent(entry.indicator_code)}`, { method: 'DELETE' });
      if (ticket !== navigationId) return;
      const nextTicket = ++navigationId;
      main.replaceChildren();
      await showDisease(nextTicket, disease.disease_id, result.message);
    } catch (error) {
      if (ticket === navigationId) status.textContent = error.message;
    } finally {
      remove.disabled = confirm.disabled = cancel.disabled = false;
    }
  };
  remove.onclick = cleanupPending ? runDelete : () => { confirmation.hidden = false; confirm.focus(); };
  confirm.onclick = runDelete;
  cancel.onclick = () => { confirmation.hidden = true; status.textContent = ''; remove.focus(); };
  return row;
}

async function showDisease(ticket, diseaseId, notice = '') {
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

    textSection(content, 'Definition', d.information.definition, d.information.definition_source);
    textSection(content, 'Causes', d.information.cause, d.information.cause_source);
    listSection(content, 'Symptoms', d.symptoms);
    textSection(content, 'Diagnosis', d.information.diagnosis, d.information.diagnosis_source);
    textSection(content, 'Treatment', d.information.treatment, d.information.treatment_source);
    listSection(content, 'Related treatments', d.treatments);
    textSection(content, 'Prevention', d.information.prevention, d.information.prevention_source);
    listSection(content, 'Transmission', d.transmission);
    if (!content.children.length) content.append(el('p', 'muted', 'Detailed descriptions are not available for this disease yet.'));

    const indicatorBlock = el('section', 'detail-section');
    indicatorBlock.append(el('h2', '', 'Linked WHO indicators'));
    if (d.indicators.length) {
      const ul = el('ul', 'indicator-list');
      d.indicators.forEach(entry => ul.append(indicatorRow(d, entry, ticket)));
      indicatorBlock.append(ul);
    } else {
      indicatorBlock.append(el('p', 'muted', 'No WHO indicator mapping has been recorded.'));
    }
    if (d.pending_indicator_cleanup?.length) {
      const pendingList = el('ul', 'indicator-list');
      d.pending_indicator_cleanup.forEach(code => pendingList.append(indicatorRow(d, { indicator_code: code }, ticket, true)));
      add(indicatorBlock, el('h3', '', 'Pending indicator cleanup'), pendingList);
    }
    const mongoSlot = el('div');
    content.append(mongoSlot, indicatorBlock);
    add(grid, content, sidebar);
    add(main, breadcrumb, pageHeading);
    if (notice) {
      const status = el('p', 'save-notice', notice);
      status.setAttribute('role', 'status');
      main.append(status);
    }
    add(main, diseaseActions(d, ticket), grid);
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

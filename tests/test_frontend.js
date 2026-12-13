'use strict';

// Run the real inline script with a small DOM stand-in and delayed HTTP replies.
// No browser packages or server are needed: node tests/test_frontend.js
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const python = fs.readFileSync(path.join(__dirname, '..', 'treningsdagbok.py'), 'utf8');
const script = python.split('<script>')[1].split('</script>')[0];
const withoutStartup = script.slice(0, script.lastIndexOf('(async()=>{'));
const activities = [...python.match(/AKTIVITETER = \(([\s\S]*?)\n\)/)[1].matchAll(/"([^"]*)"/g)]
  .map(match => match[1]);

function harness() {
  const elements = new Map();
  const listeners = new Map();
  const requests = [];
  const events = [];

  class Element {
    constructor(id, tag = 'input') {
      Object.assign(this, {id, tag, value: '', disabled: false, hidden: false,
        checked: false, open: false, dataset: {}, style: {}, controls: [], attributes: new Map(),
        resetCount: 0, closeCount: 0});
    }
    closest(selector) {
      if (selector === 'dialog') return this.dialog;
      if (selector === 'button,[data-edit]') return this.tag === 'button' ? this : null;
      if (selector === '[data-edit]') return null;
      throw Error('Unexpected closest selector: ' + selector);
    }
    matches(selector) { return selector === '[data-close]' && 'close' in this.dataset; }
    hasAttribute(name) { return this.attributes.has(name); }
    setAttribute(name, value) { this.attributes.set(name, value); }
    removeAttribute(name) { this.attributes.delete(name); }
    querySelectorAll(selector) {
      if (selector === 'input:checked') return this.controls.filter(control => control.checked);
      return this.controls;
    }
    replaceChildren(...children) { this.controls = children; }
    reset() { this.resetCount++; }
    showModal() { this.open = true; }
    close() { this.open = false; this.closeCount++; }
    scrollIntoView() {}
    focus() {}
  }

  function element(id, tag) {
    if (!elements.has(id)) elements.set(id, new Element(id, tag));
    return elements.get(id);
  }
  function dialog(id, inputs, buttons) {
    const box = element(id, 'dialog');
    for (const [names, tag] of [[inputs, 'input'], [buttons, 'button']]) {
      for (const name of names.split(' ').filter(Boolean)) {
        const control = element(name, tag);
        control.dialog = box;
        box.controls.push(control);
      }
    }
    return box;
  }

  dialog('editor',
    'fDate fActivity fTime fPlace fWeather fTemperature fKm fAvg fMax fWeight fForm fLoad fUp fNote split zlett zmoderat zhardt zmaks',
    'saveBtn remove editorClose numberOne zoneOne');
  dialog('files', 'csvFile mappingSelect', 'importBtn download downloadMobile stop filesClose');
  dialog('confirmBox', '', 'doRemove confirmClose');
  for (const id of ['newBtn', 'fileBtn']) element(id, 'button');
  for (const id of ['editorClose', 'filesClose', 'confirmClose']) element(id).dataset.close = '';
  element('splitFields').controls = ['zlett', 'zmoderat', 'zhardt', 'zmaks'].map(id => element(id));

  const context = vm.createContext({
    console, events, location: {hash: '#test-key'}, window: {scrollTo() {}},
    setTimeout: () => 0, clearTimeout() {},
    document: {
      getElementById: id => element(id),
      querySelectorAll: () => [],
      addEventListener: (name, handler) => listeners.set(name, handler),
    },
    request: (endpoint, body) => new Promise((resolve, reject) => {
      requests.push({endpoint, body, resolve, reject});
    }),
  });
  vm.runInContext(withoutStartup, context, {filename: 'treningsdagbok-inline.js'});
  const rows = ['A', 'B'].map((id, index) => ({id, dato: '2026-12-13', okt: index + 1,
    aktivitet: 'Romaskin', sted: 'Hjemme', tid: 45, intensitet: 'Lett',
    lett: 45, moderat: 0, hardt: 0, maks: 0, notat: 'Opprinnelig notat'}));
  vm.runInContext(`
    api=request;
    render=()=>events.push('render');
    toast=message=>events.push(message);
    book=${JSON.stringify({rader: rows, versjon: 'v1', aktiviteter: activities,
      soner: ['Lett', 'Moderat', 'Hardt', 'Max/distanse']})};
    page='alle';
  `, context);

  function event(target) {
    return {target, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }};
  }
  return {
    element, requests, events, rows,
    run: code => vm.runInContext(code, context),
    open: index => vm.runInContext(`editor(book.rader[${index}])`, context),
    submit: () => element('entry').onsubmit(event(element('entry'))),
    clickClose(id) {
      const click = event(element(id));
      listeners.get('click')(click);
      return click;
    },
    escape(id) {
      const cancel = event(element(id));
      listeners.get('cancel')(cancel);
      if (!cancel.defaultPrevented) element(id).close();
      return cancel;
    },
    type(id, value) {
      const input = element(id);
      if (input.disabled) return false;
      input.value = value;
      return true;
    },
  };
}

function assertLocked(h, dialogId) {
  assert.equal(h.element(dialogId).attributes.get('aria-busy'), 'true');
  for (const control of h.element(dialogId).controls) assert.equal(control.disabled, true, control.id);
  assert.equal(h.element('newBtn').disabled, true);
  assert.equal(h.element('fileBtn').disabled, true);
}

async function saveSuccess() {
  const h = harness();
  h.open(0);
  const pending = h.submit();
  assertLocked(h, 'editor');
  assert.equal(h.type('fNote', 'Endret mens lagringen venter'), false);
  assert.equal(h.element('fNote').value, 'Opprinnelig notat');
  assert.equal(h.clickClose('editorClose').defaultPrevented, true);
  assert.equal(h.escape('editor').defaultPrevented, true);
  h.open(1);
  h.element('newBtn').onclick();
  h.element('fileBtn').onclick();
  h.element('remove').onclick();
  await h.submit();
  assert.equal(h.run('editId'), 'A');
  assert.equal(h.element('entry').resetCount, 1);
  assert.equal(h.element('editor').open, true);
  assert.equal(h.element('files').open, false);
  assert.equal(h.element('confirmBox').open, false);
  assert.equal(h.requests.length, 1);
  assert.equal(h.requests[0].body.id, 'A');
  assert.equal(h.requests[0].body.rad.notat, 'Opprinnelig notat');
  h.requests[0].resolve({rader: h.rows, versjon: 'v2'});
  await pending;
  assert.equal(h.run('book.versjon'), 'v2');
  assert.equal(h.element('editor').closeCount, 1);
  assert.equal(h.element('saveBtn').disabled, false);
  assert.equal(h.element('fTime').disabled, false);
  assert.equal(h.element('zlett').disabled, true, 'Single-zone mode must stay disabled');
  assert.equal(h.element('editor').attributes.has('aria-busy'), false);
  assert.deepEqual(h.events, ['render', 'Økta er oppdatert']);
  h.open(1);
  assert.equal(h.run('editId'), 'B', 'A new dialog must be available after saving');
}

async function saveFailureAndRetry() {
  const h = harness();
  h.open(0);
  const pending = h.submit();
  h.requests[0].reject(Error('Disken er full'));
  await pending;
  assert.equal(h.element('editor').open, true);
  assert.equal(h.element('editor').closeCount, 0);
  assert.equal(h.element('formError').textContent, 'Disken er full');
  assert.equal(h.element('saveBtn').disabled, false);
  assert.equal(h.element('zlett').disabled, true);
  assert.equal(h.type('fNote', 'Notat til nytt forsøk'), true);
  const retry = h.submit();
  assertLocked(h, 'editor');
  assert.equal(h.requests.length, 2);
  assert.equal(h.requests[1].body.rad.notat, 'Notat til nytt forsøk');
  h.requests[1].resolve({rader: h.rows, versjon: 'v2'});
  await retry;
  assert.equal(h.element('editor').closeCount, 1);
}

async function deletePending() {
  const h = harness();
  h.open(0);
  h.element('remove').onclick();
  assert.equal(h.element('confirmBox').open, true);
  const pending = h.element('doRemove').onclick();
  assert.equal(h.element('confirmBox').open, false);
  assertLocked(h, 'editor');
  assert.equal(h.escape('editor').defaultPrevented, true);
  h.open(1);
  await h.element('doRemove').onclick();
  await h.submit();
  assert.equal(h.run('editId'), 'A');
  assert.equal(h.requests.length, 1);
  assert.equal(h.requests[0].endpoint, 'slett');
  assert.equal(h.requests[0].body.id, 'A');
  h.requests[0].resolve({rader: [h.rows[1]], versjon: 'v2'});
  await pending;
  assert.equal(h.element('editor').closeCount, 1);
  assert.deepEqual(h.events, ['render', 'Økta er slettet']);
}

async function importPending() {
  const h = harness();
  h.run("preview={rader:[book.rader[0]]};$('files').showModal()");
  const pending = h.element('importBtn').onclick();
  assertLocked(h, 'files');
  assert.equal(h.clickClose('filesClose').defaultPrevented, true);
  assert.equal(h.escape('files').defaultPrevented, true);
  h.open(1);
  await h.element('importBtn').onclick();
  await h.element('stop').onclick();
  assert.equal(h.requests.length, 1);
  assert.equal(h.requests[0].endpoint, 'import');
  assert.equal(h.element('editor').open, false);
  h.requests[0].resolve({rader: h.rows, versjon: 'v2'});
  await pending;
  assert.equal(h.element('files').closeCount, 1);
  assert.equal(h.element('csvFile').disabled, false);
  assert.equal(h.element('importBtn').disabled, false);
  assert.deepEqual(h.events, ['render', '1 økter importert']);
}

async function mobileImportReview() {
  const h = harness();
  const incoming = {...h.rows[0], notat: '<img src=x> Telefonnotat', vaer: 'Snø', temperatur: 0};
  const pack = {format: 'treningsdagbok.iphone', versjon: 1, rader: [incoming]};
  const preview = {mobil: true, pakke: pack, rader: [], konflikter: [
    {id: incoming.id, gammel: h.rows[0], ny: incoming},
  ], uendret: 0, avvist: [], gammel: false};
  h.run(`preview=${JSON.stringify(preview)};$('files').showModal();importPreview()`);
  assert.equal(h.element('importBtn').disabled, true, 'Changed entries require an explicit choice');
  assert.equal(h.element('importBtn').hidden, false);
  assert.ok(h.element('conflicts').innerHTML.includes('&lt;img src=x&gt;'));
  assert.ok(!h.element('conflicts').innerHTML.includes('<img'));
  await h.element('importBtn').onclick();
  assert.equal(h.requests.length, 0, 'Unselected changes must not be submitted');
  const choice = h.element('replaceA');
  choice.value = incoming.id;
  choice.checked = true;
  choice.dialog = h.element('files');
  h.element('conflicts').controls = [choice];
  h.element('files').controls.push(choice);
  h.run('importList()');
  assert.equal(h.element('importBtn').disabled, false);
  const pending = h.element('importBtn').onclick();
  assertLocked(h, 'files');
  assert.equal(h.requests[0].endpoint, 'import');
  assert.equal(JSON.stringify(h.requests[0].body.mobil), JSON.stringify(pack));
  assert.deepEqual(Array.from(h.requests[0].body.erstatt), [incoming.id]);
  assert.equal(h.requests[0].body.versjon, 'v1');
  h.requests[0].resolve({rader: [incoming, h.rows[1]], versjon: 'v2'});
  await pending;
  assert.equal(h.element('files').closeCount, 1);
  assert.deepEqual(h.events, ['render', '1 økter importert']);

  const unchanged = harness();
  unchanged.run("preview={mobil:true,pakke:{},rader:[],konflikter:[],uendret:2,avvist:[],gammel:false};importPreview()");
  assert.equal(unchanged.element('importBtn').hidden, true);
  assert.equal(unchanged.element('importBtn').disabled, true);
  assert.ok(unchanged.element('importCount').textContent.includes('2 uendret'));
}

async function weatherAndTemperatureRoundtrip() {
  assert.equal(activities[15], 'Svømming');
  for (const [weather, temperature] of [['', null], ['Snø og vind', -12.5], ['Tåke', 0], ['Innendørs', 21.5]]) {
    const h = harness();
    h.open(0);
    assert.equal(h.element('fWeather').value, '', 'Older sessions have empty weather');
    assert.equal(h.element('fTemperature').value, '', 'Older sessions have empty temperature');
    const inputTemperature = temperature == null ? '' : String(temperature).replace('.', ',');
    h.type('fWeather', weather);
    h.type('fTemperature', inputTemperature);
    h.element('fActivity').value = 'Svømming';
    const pending = h.submit();
    assertLocked(h, 'editor');
    assert.equal(h.requests[0].body.rad.vaer, weather);
    assert.equal(h.requests[0].body.rad.temperatur, inputTemperature);
    assert.equal(h.requests[0].body.rad.aktivitet, 'Svømming');
    const saved = {...h.rows[0], vaer: weather, temperatur: temperature, aktivitet: 'Svømming'};
    h.requests[0].resolve({rader: [saved, h.rows[1]], versjon: 'v2'});
    await pending;
    h.open(0);
    assert.equal(h.element('fWeather').value, weather);
    assert.equal(h.element('fTemperature').value, inputTemperature);
    assert.equal(h.element('fActivity').value, 'Svømming');
  }
}

async function weatherDisplayAndSearch() {
  const h = harness();
  const weather = 'Regn <img src=x onerror=alert(1)> & "vind"';
  h.run(`Object.assign(book.rader[0],${JSON.stringify({vaer: weather, temperatur: 0, aktivitet: 'Svømming'})})`);
  const weatherEscaped = h.run(`esc(${JSON.stringify(weather)})`);
  const sport = h.run('sport(book.rader[0])');
  assert.ok(sport.includes(weatherEscaped));
  assert.ok(sport.includes('0 °C'), 'Zero degrees must be visible');
  assert.ok(sport.includes(h.run('icons.swim')), 'Swimming has its own icon');
  assert.ok(!sport.includes('<img'));
  for (const [activity, expectedIcon] of [['Gange med sekk', 'pack'], ['Ekspedisjon', 'pack'], ['Romaskin', 'boat'], ['Gateløp', 'run']]) {
    assert.ok(h.run(`sport({...book.rader[0],aktivitet:${JSON.stringify(activity)}})`)
      .includes(h.run(`icons.${expectedIcon}`)), activity + ' keeps its icon');
  }
  const blank = h.run('sport({...book.rader[0],vaer:"",temperatur:null})');
  assert.ok(!blank.includes('class="conditions"'));
  assert.ok(!blank.includes('°C'));
  assert.ok(h.run('sport({...book.rader[0],temperatur:-12.5})').includes(h.run('num(-12.5)') + ' °C'));
  assert.ok(h.run('table(book.rader,true)').includes(weatherEscaped));
  h.run('showDay("2026-12-13")');
  assert.ok(h.element('daylist').innerHTML.includes(weatherEscaped), 'Day dialog shows weather too');
  h.element('search').value = 'REGN';
  h.run('filterResults()');
  assert.ok(h.element('results').innerHTML.includes('data-edit="A"'));
  assert.ok(!h.element('results').innerHTML.includes('data-edit="B"'));
}

(async () => {
  for (const test of [saveSuccess, saveFailureAndRetry, deletePending, importPending, mobileImportReview,
    weatherAndTemperatureRoundtrip, weatherDisplayAndSearch]) {
    await test();
    console.log('PASS', test.name);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });

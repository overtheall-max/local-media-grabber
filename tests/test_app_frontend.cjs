const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// Run the actual refresh handler with delayed task responses and visible UI state.
const source = fs.readFileSync(path.join(__dirname, '../src/media_grabber/static/app.js'), 'utf8');
const handler = source.slice(source.indexOf('async function refresh(){'), source.indexOf('function schedulePoll(){'));

async function main() {
  let resolveTask, taskRead = false;
  const waiting = new Promise(resolve => { resolveTask = resolve; });
  const nodes = new Map(), chosen = [];
  const context = {
    page: 'download', pendingSelection: 'new-task', refreshing: false, refreshAgain: false,
    historyPages: 1, allTasks: [], listId: null, loadingAll: false,
    window: {}, terminal: new Set(['FAILED', 'CANCELLED']),
    $: id => { if (!nodes.has(id)) nodes.set(id, {}); return nodes.get(id); },
    taskQuery: () => 'kind=download&state=all', renderTasks() {}, schedulePoll() {},
    notice() {}, queueMicrotask,
    api: async route => {
      if (route.startsWith('/api/history?')) return [];
      if (route === '/api/tasks/new-task') { taskRead = true; return waiting; }
      throw new Error('Unexpected request: ' + route);
    },
    choose: task => { chosen.push(task.id); context.page = 'download'; },
  };
  vm.createContext(context);
  vm.runInContext(handler, context);
  const first = vm.runInContext('refresh()', context);
  for (let i = 0; !taskRead && i < 10; i++) await Promise.resolve();
  assert.equal(taskRead, true);
  // The user changes sections while the selected task's response is in flight.
  context.page = 'ai';
  resolveTask({id: 'new-task', status: 'READY'});
  await first;
  assert.equal(context.page, 'ai', 'a late download response must not switch the user away from AI audio');
  assert.deepEqual(chosen, []);
  assert.equal(context.pendingSelection, 'new-task', 'keep the selection for the user returning to downloads');
  context.page = 'download';
  await vm.runInContext('refresh()', context);
  assert.deepEqual(chosen, ['new-task']);
  assert.equal(context.pendingSelection, null);
  await savedPlaylistRecovery();
  conversionFormats();
  console.log('Main frontend: late task response isolation, saved-playlist recovery, and ALAC conversion metadata pass.');
}

function conversionFormats() {
  const html = fs.readFileSync(path.join(__dirname, '../src/media_grabber/static/index.html'), 'utf8');
  assert.match(html, /<option value="alac">ALAC · Apple 无损音频 \(\.m4a\)<\/option>/);
  const context = { duration: () => '0:02' };
  vm.createContext(context);
  const decl = source.slice(source.indexOf('const formats='), source.indexOf('\n', source.indexOf('const formats=')));
  const metaFn = source.slice(source.indexOf('function taskMeta(t){'), source.indexOf('function renderTasks(){'));
  vm.runInContext(decl + '\n' + metaFn + '\nthis.formats = formats;', context);
  assert.ok(context.formats.includes('alac'), 'per-file conversion selector must include alac');
  const meta = vm.runInContext(`taskMeta({
    kind: 'convert', target_format: 'alac', formats: [], selection: [],
    duration: 2, result: { filename: 'sample.m4a', path: '/tmp/sample.m4a', probe: { bytes: 1048576, duration: 2 } }
  })`, context);
  assert.match(meta, / · ALAC · /, 'completed ALAC conversion must keep ALAC label even though file suffix is .m4a');
}

async function savedPlaylistRecovery() {
  const nodes = new Map(), requests = [], rendered = [], messages = [];
  const saved = {id: 'saved-list', title: 'Saved', status: 'INTERRUPTED', entries: [],
    source_url: 'https://example.org/list', offset: 200, limit: 50};
  const context = {
    page: 'download', listId: null, listSource: 'stale-source', lastList: null,
    listOpenGeneration: 0, pendingSelection: 'old-task', selected: {}, loadingAll: true,
    batchKey: 'old-batch', selectedItems: new Set(['old-item']), labels: {INTERRUPTED: '已中断'},
    Option: function(text, value) { this.text = text; this.value = value; },
    $: id => {
      if (!nodes.has(id)) nodes.set(id, {value: '', dataset: {}, disabled: false,
        replaceChildren(...options) { this.options = options; this.value = options[0]?.value || ''; },
        add(option) { this.options.push(option); }});
      return nodes.get(id);
    },
    api: async (route, body) => {
      requests.push({route, body});
      if (route === '/api/playlists') return [saved];
      if (route === '/api/playlists/saved-list') return saved;
      if (route === '/api/playlists/analyze') return {...saved, status: 'RESOLVING'};
      throw new Error('Unexpected request: ' + route);
    },
    renderList: value => { rendered.push(value.id); context.lastList = value; },
    notice: message => messages.push(message), schedulePoll() {},
  };
  vm.createContext(context);
  vm.runInContext(source.slice(source.indexOf('async function listSavedPlaylists(){'), source.indexOf('function describe(')), context);
  vm.runInContext(source.slice(source.indexOf('async function loadNext(){'), source.indexOf("$('load-more').onclick=")), context);
  assert.equal(requests.length, 0, 'initializing controls must not automatically open old lists');
  await vm.runInContext('listSavedPlaylists()', context);
  assert.equal(context.listId, null, 'listing saved choices must not select one');
  assert.deepEqual(rendered, []);
  context.$('saved-list').value = saved.id;
  context.$('url').value = 'https://wrong.example/unrelated-list';
  await vm.runInContext('openSavedPlaylist()', context);
  assert.equal(context.listId, saved.id);
  assert.equal(context.$('url').value, saved.source_url);
  assert.equal(context.listSource, saved.source_url);
  assert.equal(context.pendingSelection, null);
  assert.equal(context.selectedItems.size, 0);
  assert.equal(context.loadingAll, false);
  await vm.runInContext('loadNext()', context);
  const retry = requests.at(-1);
  assert.equal(retry.route, '/api/playlists/analyze');
  assert.equal(retry.body.playlist_id, saved.id);
  assert.equal(retry.body.url, saved.source_url);
  assert.equal(retry.body.offset, 200, 'interrupted parsing resumes the interrupted page');
  assert.equal(retry.body.limit, 50);
  assert.equal(context.lastList.status, 'RESOLVING');

  // A sensitive source was not persisted: never reuse an unrelated URL in the field.
  saved.source_url = '';
  await vm.runInContext('openSavedPlaylist()', context);
  assert.equal(context.$('url').value, '');
  assert.equal(context.listSource, '');
  const before = requests.length;
  await vm.runInContext('loadNext()', context);
  assert.equal(requests.length, before);
  assert.match(messages.at(-1), /重新粘贴/);
  context.$('url').value = 'https://example.org/list?token=new';
  await vm.runInContext('loadNext()', context);
  assert.equal(requests.at(-1).body.url, 'https://example.org/list?token=new');

  // A poll begun before retry must not revert the accepted new parsing state.
  let resolveOld, oldRead = false;
  const oldPoll = new Promise(resolve => { resolveOld = resolve; });
  Object.assign(context, {refreshing: false, refreshAgain: false, historyPages: 1,
    allTasks: [], window: {}, terminal: new Set(['FAILED']), queueMicrotask,
    taskQuery: () => 'kind=download', renderTasks() {},
    lastList: {...saved, status: 'FAILED', has_more: true}});
  context.api = async (route, body) => {
    if (route.startsWith('/api/history?')) return [];
    if (route === '/api/playlists/saved-list') { oldRead = true; return oldPoll; }
    if (route === '/api/playlists/analyze') return {...saved, status: 'RESOLVING'};
    throw new Error('Unexpected request: ' + route);
  };
  vm.runInContext(handler, context);
  const refreshing = vm.runInContext('refresh()', context);
  for (let i = 0; !oldRead && i < 10; i++) await Promise.resolve();
  assert.equal(oldRead, true);
  context.loadingAll = true;
  await vm.runInContext('loadNext()', context);
  resolveOld({...saved, status: 'FAILED'});
  await refreshing;
  assert.equal(context.lastList.status, 'RESOLVING', 'a stale poll cannot overwrite a new retry');
  assert.equal(context.loadingAll, true, 'a stale failure cannot cancel loading the complete list');
}

main().catch(error => { console.error(error); process.exitCode = 1; });

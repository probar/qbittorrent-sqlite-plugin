# VERSION: 0.90
# AUTHOR: Bluewave2
# SPECIAL THANKS: To all official qBittorrent plugin repository code contributors and plugin development guide contributors
#
# LICENSING INFORMATION
# THIS SOFTWARE IS PROVIDED AS IS WITH NO WARRANTY OF ANY KIND, USE AT YOUR OWN RISK
#
#
#  https://github.com/Bluewave2/qbittorrent-sqlite-plugin
#
#

import datetime
import glob
import json
import os
import pathlib
import re
import secrets
import sqlite3
import string
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from novaprinter import prettyPrinter # type: ignore

PLUGIN_DIR = os.path.dirname(os.path.realpath(__file__))
CONFIG_FILE = 'sqliteplugin.json'
CONFIG_PATH = os.path.join(PLUGIN_DIR, CONFIG_FILE)
CONFIG_DATA = {
    'DB_PATH': None,
    'EXCLUDED_CAT': None,  # comma-separated
    'EXCLUDED_NAME': None, # comma-separated
    'SETUP_DONE': False,
}
DB_EXTENSIONS = ('.sqlite', '.sqlite3', '.db')
REQUIRED_COLUMNS = {'hash', 'title', 'dt', 'cat', 'size', 'imdb'}
SETTINGS_QUERY = ':settings'  # searching for this opens the settings page
SETUP_TIMEOUT = 300           # seconds to wait for the settings page

def load_configuration():
    try:
        with open(CONFIG_PATH, encoding='utf-8') as f:
            CONFIG_DATA.update(json.load(f))
    except Exception:
        save_configuration()

def save_configuration():
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        f.write(json.dumps(CONFIG_DATA, indent=4, sort_keys=True))

load_configuration()


def split_terms(value):
    """'xxx, Fort' -> ['xxx', 'fort']"""
    return [t.strip().lower() for t in (value or '').split(',') if t.strip()]

def connect_readonly(db_path):
    return sqlite3.connect(pathlib.Path(os.path.abspath(db_path)).as_uri() + "?mode=ro", uri=True)

def check_db(db_path):
    """Return an error message, or None if db_path is a usable database."""
    if not db_path or not os.path.isfile(db_path):
        return "File not found."
    try:
        with connect_readonly(db_path) as con:
            columns = {row[1] for row in con.execute("PRAGMA table_info(items)")}
    except sqlite3.Error as e:
        return "Not a SQLite database ({}).".format(e)
    missing = REQUIRED_COLUMNS - columns
    if missing:
        return "No 'items' table with columns: " + ", ".join(sorted(missing))
    return None

def find_db_next_to_plugin():
    """A single database file next to the plugin, used when no browser can be opened."""
    found = [p for p in glob.glob(os.path.join(PLUGIN_DIR, '*')) if p.lower().endswith(DB_EXTENSIONS)]
    return found[0] if len(found) == 1 else None

def like_to_regex(pattern):
    """SQL LIKE pattern -> compiled regex with the same meaning ('%' any run, '_' any character)."""
    return re.compile(''.join('.*' if c == '%' else '.' if c == '_' else re.escape(c) for c in pattern), re.DOTALL)

def index_ranges(indexes):
    """[3, 4, 5, 9] -> '3-5,9' (the BEP 53 'so' format)."""
    ranges = []
    for i in sorted(set(indexes)):
        if ranges and i == ranges[-1][1] + 1:
            ranges[-1][1] = i
        else:
            ranges.append([i, i])
    return ','.join(str(a) if a == b else '{}-{}'.format(a, b) for a, b in ranges)

def to_timestamp(dt):
    """'2019-05-01 12:00:00' -> unix time; -1 (unknown) when it can't be parsed."""
    try:
        return int(datetime.datetime.fromisoformat(str(dt)).timestamp())
    except ValueError:
        return -1


# ---------------------------------------------------------------------------
# Settings page
#
# A one-shot web server on 127.0.0.1 serves the settings form and a folder
# browser, and the default browser is pointed at it. Standard library only, so
# it works anywhere qBittorrent's Python does. A random token in the URL keeps
# other local programs and web pages from talking to it.
# ---------------------------------------------------------------------------

def list_dir(path, show_all):
    """Folder browser listing. An empty path on Windows lists the drives."""
    if not path and os.name == 'nt':
        drives = [d + ':\\' for d in string.ascii_uppercase if os.path.exists(d + ':\\')]
        return {'path': '', 'parent': None, 'dirs': drives, 'files': []}
    path = os.path.abspath(path or os.path.expanduser('~'))
    dirs, files = [], []
    for entry in sorted(os.scandir(path), key=lambda e: e.name.lower()):
        if entry.name.startswith('.'):
            continue
        try:
            if entry.is_dir():
                dirs.append(entry.name)
            elif show_all or entry.name.lower().endswith(DB_EXTENSIONS):
                files.append(entry.name)
        except OSError:
            pass
    parent = os.path.dirname(path)
    if parent == path: # filesystem root
        parent = '' if os.name == 'nt' else None
    return {'path': path, 'parent': parent, 'dirs': dirs, 'files': files}

def settings_page(first_run):
    """Show the settings page; block until saved, cancelled or timed out. Returns True if saved."""
    token = secrets.token_urlsafe(16)
    result = {'saved': False}
    done = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, ctype='application/json', status=200):
            data = body.encode('utf-8') if isinstance(body, str) else json.dumps(body).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', ctype + '; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)

        def route(self):
            url = urllib.parse.urlsplit(self.path)
            prefix = '/' + token + '/'
            if not url.path.startswith(prefix):
                self.send({'error': 'not found'}, status=404)
                return None, None
            return url.path[len(prefix):], urllib.parse.parse_qs(url.query)

        def do_GET(self):
            route, query = self.route()
            if route == '':
                self.send(SETTINGS_HTML, 'text/html')
            elif route == 'api/state':
                db = CONFIG_DATA['DB_PATH'] or find_db_next_to_plugin() or ''
                self.send({
                    'db_path': db,
                    'db_error': check_db(db) if db else None,
                    'excluded_cat': CONFIG_DATA['EXCLUDED_CAT'] or '',
                    'excluded_name': CONFIG_DATA['EXCLUDED_NAME'] or '',
                    'start_dir': os.path.dirname(db) if db else os.path.expanduser('~'),
                    'first_run': first_run,
                    'config_path': CONFIG_PATH,
                    'settings_query': SETTINGS_QUERY,
                })
            elif route == 'api/ls':
                try:
                    self.send(list_dir(query.get('path', [''])[0], query.get('all', ['0'])[0] == '1'))
                except OSError as e:
                    self.send({'error': e.strerror or str(e)}, status=400)
            elif route is not None:
                self.send({'error': 'not found'}, status=404)

        def do_POST(self):
            route, _ = self.route()
            if route == 'api/save':
                form = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or '{}')
                db = (form.get('db_path') or '').strip()
                error = check_db(db)
                if error:
                    self.send({'error': error}, status=400)
                    return
                CONFIG_DATA['DB_PATH'] = db
                CONFIG_DATA['EXCLUDED_CAT'] = ', '.join(split_terms(form.get('excluded_cat'))) or None
                CONFIG_DATA['EXCLUDED_NAME'] = ', '.join(split_terms(form.get('excluded_name'))) or None
                CONFIG_DATA['SETUP_DONE'] = True
                save_configuration()
                result['saved'] = True
                self.send({'ok': True})
                done.set()
            elif route == 'api/cancel':
                self.send({'ok': True})
                done.set()
            elif route is not None:
                self.send({'error': 'not found'}, status=404)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:{}/{}/'.format(server.server_address[1], token)
    try:
        if not webbrowser.open(url):
            print("sqliteplugin: open " + url + " to configure the plugin", file=sys.stderr)
        done.wait(SETUP_TIMEOUT)
        time.sleep(0.2) # let the last response reach the browser
    finally:
        server.shutdown()
        server.server_close()
    return result['saved']


SETTINGS_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SQLite plugin settings</title>
<style>
:root { color-scheme: light dark; --bg:#f6f7f9; --card:#fff; --fg:#1d2330; --muted:#667085; --line:#d9dde5;
        --accent:#2f6fde; --accent-fg:#fff; --hover:#eef2fb; --err:#c4320a; --ok:#11804a; }
@media (prefers-color-scheme: dark) { :root { --bg:#14171c; --card:#1d2128; --fg:#e6e8ec; --muted:#98a2b3;
        --line:#323844; --accent:#5b8ff0; --accent-fg:#0d1117; --hover:#262c36; --err:#f97066; --ok:#47cd89; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width:760px; margin:32px auto; padding:0 16px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:20px 22px; margin-bottom:16px; }
h1 { font-size:21px; margin:0 0 4px; } h2 { font-size:15px; margin:0 0 12px; }
p.sub { color:var(--muted); margin:0 0 20px; }
label { display:block; font-weight:600; margin:14px 0 4px; } label:first-of-type { margin-top:0; }
.hint { color:var(--muted); font-size:13px; margin-top:4px; }
input[type=text] { width:100%; padding:8px 10px; border:1px solid var(--line); border-radius:7px; background:var(--bg); color:var(--fg); font:inherit; }
input[type=text]:focus { outline:2px solid var(--accent); outline-offset:-1px; }
.row { display:flex; gap:8px; align-items:center; }
button { font:inherit; padding:8px 16px; border-radius:7px; border:1px solid var(--line); background:var(--card); color:var(--fg); cursor:pointer; }
button:hover { background:var(--hover); }
button.primary { background:var(--accent); border-color:var(--accent); color:var(--accent-fg); font-weight:600; }
button.small { padding:4px 10px; font-size:13px; }
.status { font-size:13px; margin-top:6px; min-height:1.2em; }
.status.err { color:var(--err); } .status.ok { color:var(--ok); }
.browser { border:1px solid var(--line); border-radius:7px; margin-top:10px; }
.bar { display:flex; gap:8px; align-items:center; padding:8px; border-bottom:1px solid var(--line); }
.bar code { flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; font-size:13px; }
.bar label { margin:0; font-weight:normal; font-size:13px; white-space:nowrap; }
ul { list-style:none; margin:0; padding:4px 0; max-height:280px; overflow:auto; }
li { padding:5px 12px; cursor:pointer; display:flex; gap:8px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
li:hover { background:var(--hover); } li.sel { background:var(--accent); color:var(--accent-fg); }
li .ico { width:1.2em; text-align:center; flex:none; } li.empty { color:var(--muted); cursor:default; }
.actions { display:flex; gap:8px; justify-content:flex-end; }
.done { text-align:center; padding:40px 20px; } .done h1 { margin-bottom:8px; }
code { font-family:ui-monospace, "Cascadia Mono", Menlo, monospace; }
</style></head>
<body><main>
<div id="form">
  <h1>SQLite plugin settings</h1>
  <p class="sub" id="intro"></p>
  <div class="card">
    <h2>Database</h2>
    <label for="db">Database file</label>
    <input type="text" id="db" placeholder="Pick a file below or paste its full path" spellcheck="false">
    <div class="status" id="dbstatus"></div>
    <div class="browser">
      <div class="bar">
        <button class="small" id="up" title="Parent folder">&uarr; Up</button>
        <code id="cwd"></code>
        <label><input type="checkbox" id="all"> Show all files</label>
      </div>
      <ul id="list"></ul>
    </div>
  </div>
  <div class="card">
    <h2>Exclusions</h2>
    <label for="cat">Excluded categories</label>
    <input type="text" id="cat" placeholder="e.g. xxx">
    <div class="hint">Comma-separated. Results whose category contains any of these are hidden.</div>
    <label for="name">Excluded title words</label>
    <input type="text" id="name" placeholder="e.g. fort, cam">
    <div class="hint">Comma-separated. Results whose title contains any of these are hidden.</div>
  </div>
  <div class="actions">
    <button id="cancel">Cancel</button>
    <button class="primary" id="save">Save</button>
  </div>
</div>
<div id="done" class="card done" hidden>
  <h1 id="donetitle">Settings saved</h1>
  <p class="sub" id="donetext"></p>
</div>
</main>
<script>
const $ = id => document.getElementById(id);
let cwd = null, parent = null, state = null;

async function api(path, body) {
  const r = await fetch('api/' + path, body === undefined ? {} :
    {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
function setStatus(msg, cls) { const s = $('dbstatus'); s.textContent = msg || ''; s.className = 'status ' + (cls || ''); }
function join(dir, name) { if (!dir) return name; const sep = dir.includes('\\') ? '\\' : '/'; return dir.endsWith(sep) ? dir + name : dir + sep + name; }

async function browse(path) {
  let d;
  try { d = await api('ls?path=' + encodeURIComponent(path) + '&all=' + ($('all').checked ? 1 : 0)); }
  catch (e) { setStatus(e.message, 'err'); return; }
  cwd = d.path; parent = d.parent;
  $('cwd').textContent = cwd || 'Computer'; $('cwd').title = cwd;
  $('up').disabled = parent === null;
  const ul = $('list'); ul.innerHTML = '';
  const add = (ico, name, onclick, cls) => {
    const li = document.createElement('li');
    li.innerHTML = '<span class="ico"></span><span></span>';
    li.firstChild.textContent = ico; li.lastChild.textContent = name;
    if (cls) li.className = cls;
    if (onclick) li.onclick = onclick;
    ul.appendChild(li); return li;
  };
  d.dirs.forEach(n => add('\u{1F4C1}', n, () => browse(join(cwd, n))));
  d.files.forEach(n => {
    const full = join(cwd, n);
    const li = add('\u{1F5C4}', n, () => { $('db').value = full; markSelected(); setStatus(''); });
    li.dataset.path = full;
  });
  if (!d.dirs.length && !d.files.length) add('', $('all').checked ? 'Empty folder' : 'No database files here', null, 'empty');
  markSelected();
}
function markSelected() { document.querySelectorAll('li[data-path]').forEach(li => li.classList.toggle('sel', li.dataset.path === $('db').value)); }

async function init() {
  state = await api('state');
  $('intro').innerHTML = state.first_run
    ? 'First-time setup. Pick the database to search. You can reopen this page later by searching for <code></code> with this plugin.'
    : 'Reopen this page any time by searching for <code></code> with this plugin.';
  $('intro').querySelector('code').textContent = state.settings_query;
  $('db').value = state.db_path; $('cat').value = state.excluded_cat; $('name').value = state.excluded_name;
  if (state.db_error) setStatus(state.db_error, 'err');
  browse(state.start_dir);
}
function finish(title, text) { $('form').hidden = true; $('done').hidden = false; $('donetitle').textContent = title; $('donetext').textContent = text; }

$('up').onclick = () => browse(parent);
$('all').onchange = () => browse(cwd);
$('db').oninput = markSelected;
$('save').onclick = async () => {
  try {
    await api('save', {db_path: $('db').value, excluded_cat: $('cat').value, excluded_name: $('name').value});
    finish('Settings saved', 'You can close this tab and go back to qBittorrent.' +
      (state.first_run ? ' Your search is running now.' : ''));
  } catch (e) { setStatus(e.message, 'err'); }
};
$('cancel').onclick = async () => { try { await api('cancel', {}); } catch (e) {} finish('Cancelled', 'Nothing was changed. You can close this tab.'); };
init().catch(e => setStatus('The plugin is no longer waiting for this page (' + e.message + '). Search again in qBittorrent to reopen it.', 'err'));
</script>
</body></html>
"""


class sqliteplugin(object):

    url = "Local SQLite Database"
    name = 'SQLite plugin'
    supported_categories = {
        'all': '%',
        'tv': '%tv%',
        'movies': '%movies%',
        'games': '%games%',
        'books': '%ebooks%',
        'music': '%music%',
        'software': '%software%'
    }

    def setup(self):
        """Make sure a usable database is configured. Returns its path, or None."""
        if check_db(CONFIG_DATA['DB_PATH']) is None:
            return CONFIG_DATA['DB_PATH']
        if not settings_page(first_run=True):
            # No browser, or the page was cancelled: fall back to a database next to the plugin.
            db = find_db_next_to_plugin()
            if db is None or check_db(db) is not None:
                print("sqliteplugin: no database configured; search for " + SETTINGS_QUERY + " or set DB_PATH in " + CONFIG_PATH, file=sys.stderr)
                return None
            CONFIG_DATA['DB_PATH'] = db
            save_configuration()
        return CONFIG_DATA['DB_PATH']

    def search(self, what, cat='all'):
        # qBittorrent passes the query URL-encoded.
        what = urllib.parse.unquote(what).strip().lower()
        if what == SETTINGS_QUERY:
            settings_page(first_run=False)
            return

        db_path = self.setup()
        if db_path is None:
            return

        # Titles in the database use dots instead of spaces, so a space matches any single character (LIKE '_').
        pattern = "%" + what.replace(" ", "_") + "%"
        filters = " AND lower(i.cat) LIKE ?"
        filter_params = [self.supported_categories.get(cat, '%')]
        for term in split_terms(CONFIG_DATA['EXCLUDED_CAT']):
            filters += " AND lower(i.cat) NOT LIKE ?"
            filter_params.append("%" + term + "%")
        for term in split_terms(CONFIG_DATA['EXCLUDED_NAME']):
            filters += " AND lower(i.title) NOT LIKE ?"
            filter_params.append("%" + term + "%")

        with connect_readonly(db_path) as con:
            torrents = con.execute("SELECT i.hash, i.title, i.dt, i.size, i.imdb FROM items i"
                                   " WHERE lower(i.title) LIKE ?" + filters, [pattern] + filter_params).fetchall()
            files = []
            file_columns = {row[1] for row in con.execute("PRAGMA table_info(files)")}
            if file_columns:
                # alt_id / alt_title are optional columns; older files tables lack them.
                alt = {c: "f." + c if c in file_columns else "NULL" for c in ('alt_id', 'alt_title')}
                # Files whose path matches, in torrents with more than one file (a single-file
                # torrent is already covered by its torrent row), or whose alt_id/alt_title matches.
                files = con.execute("SELECT i.hash, i.title, i.dt, i.imdb, f.idx, f.path, f.size, {alt_title}"
                                    " FROM files f JOIN items i ON i.hash = f.hash"
                                    " WHERE ((lower(f.path) LIKE ? AND (SELECT count(*) FROM files g WHERE g.hash = f.hash) > 1)"
                                    "        OR lower({alt_id}) LIKE ? OR lower({alt_title}) LIKE ?)".format(**alt) + filters +
                                    " ORDER BY i.hash, f.idx", [pattern] * 3 + filter_params).fetchall()

        dbname = os.path.basename(db_path)
        def result(hash_, title, dt, imdb, name, size, indexes=None):
            link = "magnet:?xt=urn:btih:{}&dn={}".format(hash_.lower(), urllib.parse.quote(title))
            if indexes is not None:
                link += "&so=" + index_ranges(indexes) # BEP 53: download only these files
            prettyPrinter({
                "link": link,
                "name": name,
                "size": str(size or 0) + " B",
                "seeds": -1,
                "leech": -1,
                "engine_url": dbname,
                "desc_link": "https://www.imdb.com/title/{}/".format(imdb) if imdb else "",
                "pub_date": to_timestamp(dt),
            })

        for hash_, title, dt, size, imdb in torrents:
            result(hash_, title, dt, imdb, title, size)

        # A folder matches when its own name matches; every file under it then matched too.
        folder_matches = like_to_regex(pattern)
        folders = {}
        for hash_, title, dt, imdb, idx, path, size, alt_title in files:
            parts = path.split('/')[:-1]
            for depth in range(1, len(parts) + 1):
                if folder_matches.fullmatch(parts[depth - 1].lower()):
                    folders.setdefault((hash_, title, dt, imdb, '/'.join(parts[:depth])), []).append((idx, size))
        for (hash_, title, dt, imdb, folder), members in folders.items():
            if len(members) > 1:
                result(hash_, title, dt, imdb, title + " \u203a " + folder + "/",
                       sum(size or 0 for _, size in members), [idx for idx, _ in members])

        for hash_, title, dt, imdb, idx, path, size, alt_title in files:
            name = title + " \u203a " + path
            result(hash_, title, dt, imdb, alt_title + " \u2014 " + name if alt_title else name, size, [idx])

    def download_torrent(self, info):
        # Links are already magnet links; qBittorrent expects "<path or magnet> <url>".
        print(info + " " + info)

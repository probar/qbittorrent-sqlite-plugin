# VERSION: 0.60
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
import shutil
import sqlite3
import subprocess
import sys
import urllib.parse

from novaprinter import prettyPrinter # type: ignore

PLUGIN_DIR = os.path.dirname(os.path.realpath(__file__))
CONFIG_FILE = 'sqliteplugin.json'
CONFIG_PATH = os.path.join(PLUGIN_DIR, CONFIG_FILE)
CONFIG_DATA = {
    'DB_PATH': None,
    'EXCLUDED_CAT': None,
    'EXCLUDED_NAME': None,
    'SETUP_DONE': False,
}
DB_EXTENSIONS = ('*.sqlite', '*.sqlite3', '*.db')

def load_configuration():
    global CONFIG_DATA
    try:
        with open(CONFIG_PATH, encoding='utf-8') as f:
            CONFIG_DATA.update(json.load(f))
    except Exception:
        save_configuration()

def save_configuration():
    with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
        f.write(json.dumps(CONFIG_DATA, indent=4, sort_keys=True))

load_configuration()


# ---------------------------------------------------------------------------
# Dialogs
#
# tkinter is used when it's available (always on Windows). Many Linux distros
# ship Python without it, so fall back to zenity (GTK) or kdialog (KDE).
# Every function returns None when the user cancels or no dialog tool exists.
# ---------------------------------------------------------------------------

def _tk_root():
    try:
        import tkinter as tk
        root = tk.Tk()
    except Exception: # ImportError (no tkinter) or TclError (no display)
        return None
    root.withdraw()
    root.attributes('-topmost', True)
    return root

def _run_dialog(cmd):
    """Run a zenity/kdialog command; return its stripped stdout, or None on cancel."""
    try:
        res = subprocess.run(cmd, capture_output=True, text=True)
    except OSError:
        return None
    return res.stdout.strip() if res.returncode == 0 else None

def _linux_dialog_tool():
    for tool in ('zenity', 'kdialog'):
        if shutil.which(tool):
            return tool
    return None

def ask_file(title):
    root = _tk_root()
    if root is not None:
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=root, title=title)
        root.destroy()
        return path or None
    tool = _linux_dialog_tool()
    if tool == 'zenity':
        return _run_dialog(['zenity', '--file-selection', '--title', title]) or None
    if tool == 'kdialog':
        return _run_dialog(['kdialog', '--title', title, '--getopenfilename', os.path.expanduser('~')]) or None
    return None

def ask_string(title, prompt):
    root = _tk_root()
    if root is not None:
        from tkinter import simpledialog
        res = simpledialog.askstring(title, prompt, parent=root)
        root.destroy()
        return res or None
    tool = _linux_dialog_tool()
    if tool == 'zenity':
        return _run_dialog(['zenity', '--entry', '--title', title, '--text', prompt]) or None
    if tool == 'kdialog':
        return _run_dialog(['kdialog', '--title', title, '--inputbox', prompt]) or None
    return None

def find_db_next_to_plugin():
    """Fallback when no dialog can be shown: a single database file next to the plugin."""
    found = [p for ext in DB_EXTENSIONS for p in glob.glob(os.path.join(PLUGIN_DIR, ext))]
    return found[0] if len(found) == 1 else None


def to_timestamp(dt):
    """'2019-05-01 12:00:00' -> unix time; -1 (unknown) when it can't be parsed."""
    try:
        return int(datetime.datetime.fromisoformat(str(dt)).timestamp())
    except ValueError:
        return -1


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
        """First-time setup. Returns the database path, or None if none is configured."""
        if not CONFIG_DATA['DB_PATH']:
            CONFIG_DATA['DB_PATH'] = ask_file("Select the SQLite database") or find_db_next_to_plugin()
            if not CONFIG_DATA['DB_PATH']:
                print("sqliteplugin: no database selected; set DB_PATH in " + CONFIG_PATH, file=sys.stderr)
                return None
            save_configuration()

        if not CONFIG_DATA['SETUP_DONE']:
            if CONFIG_DATA['EXCLUDED_CAT'] is None:
                CONFIG_DATA['EXCLUDED_CAT'] = ask_string("Excluded Category", "Enter ONE category to exclude (string)")
            if CONFIG_DATA['EXCLUDED_NAME'] is None:
                CONFIG_DATA['EXCLUDED_NAME'] = ask_string("Excluded Name", "Enter ONE name (title) to exclude (string, i.e. Fort, no results with fort will show up)")
            CONFIG_DATA['SETUP_DONE'] = True
            save_configuration()

        return CONFIG_DATA['DB_PATH']

    def search(self, what, cat='all'):
        db_path = self.setup()
        if db_path is None:
            return

        # qBittorrent passes the query URL-encoded. Titles in the database use dots
        # instead of spaces, so a space matches any single character (LIKE '_').
        what = urllib.parse.unquote(what).strip().lower()
        sql = "SELECT hash, title, dt, cat, size, imdb FROM items WHERE lower(cat) LIKE ? AND lower(title) LIKE ?"
        params = [self.supported_categories.get(cat, '%'), "%" + what.replace(" ", "_") + "%"]
        if CONFIG_DATA['EXCLUDED_CAT']:
            sql += " AND lower(cat) NOT LIKE ?"
            params.append("%" + CONFIG_DATA['EXCLUDED_CAT'].lower() + "%")
        if CONFIG_DATA['EXCLUDED_NAME']:
            sql += " AND lower(title) NOT LIKE ?"
            params.append("%" + CONFIG_DATA['EXCLUDED_NAME'].lower() + "%")

        uri = pathlib.Path(os.path.abspath(db_path)).as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as con:
            rows = con.execute(sql, params).fetchall()

        dbname = os.path.basename(db_path)
        for hash_, title, dt, category, size, imdb in rows:
            prettyPrinter({
                "link": "magnet:?xt=urn:btih:{}&dn={}".format(hash_.lower(), urllib.parse.quote(title)),
                "name": title,
                "size": str(size or 0) + " B",
                "seeds": -1,
                "leech": -1,
                "engine_url": dbname,
                "desc_link": "https://www.imdb.com/title/{}/".format(imdb) if imdb else "",
                "pub_date": to_timestamp(dt),
            })

    def download_torrent(self, info):
        # Links are already magnet links; qBittorrent expects "<path or magnet> <url>".
        print(info + " " + info)

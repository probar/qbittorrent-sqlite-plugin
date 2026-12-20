# qbittorrent-sqlite-plugin

Alpha release, functionality not guaranteed.
Works on Windows and Linux.

Current functionality is for a specific (popular) database, code alteration is required for usage with other databases. (TBD)
-----
# How to use?
1. Add the ```.py``` and ```.ico``` files to the qBittorrent search engines folder:
   - Windows: ```%localappdata%\qBittorrent\nova3\engines\```
   - Linux: ```~/.local/share/qBittorrent/nova3/engines/``` (Flatpak: ```~/.var/app/org.qbittorrent.qBittorrent/data/qBittorrent/nova3/engines/```)
2. Run qBittorrent
3. View -> Check "Search Engine"
4. Switch to "Search" tab
5. Click "Search plugins..."
6. "Install a new one" -> "Local file" -> select the .py file
7. Search for something using the plugin. A settings page opens in your web browser (nothing else to install, it runs on Python's standard library):
   - pick the SQLite database file with the folder browser (or paste its full path)
   - optionally list categories to exclude, comma-separated (e.g. ```xxx```)
   - optionally list title words to exclude, comma-separated (e.g. ```fort``` hides every result with Fort anywhere in the title)
8. Click Save. The search runs, and your settings are saved to ```sqliteplugin.json``` in the engines folder.
9. To change the settings later, search for ```:settings``` with this plugin and the page opens again. You can also edit ```sqliteplugin.json``` in a text editor.
10. If no browser can be opened, put the database file (```.sqlite```, ```.sqlite3``` or ```.db```) in the engines folder and it is picked up automatically.
11. In case of any problems, delete the sqliteplugin.json file entirely and set it up again

# Finding files inside torrents
If the database also has a `files` table, searches match file and folder names inside torrents too. Each match is its own result (e.g. `Show.Complete › Season 2/S02E01.mkv`), and its magnet link carries the `so=` parameter ([BEP 53](https://bittorrent.org/beps/bep_0053.html)), so only that file or folder is selected for download. This needs qBittorrent 5.3 or newer; older versions ignore `so=` and select the whole torrent.

`torrents2db.py` builds that table from `.torrent` files (standard library only):

```
python3 torrents2db.py rarbg_db.sqlite ~/torrents/            # add file lists to an existing database
python3 torrents2db.py my.sqlite a.torrent b.torrent --category tv   # or build a new database
```

Torrents not yet in the `items` table are added to it. The table layout:

```sql
CREATE TABLE files (
  hash TEXT,     -- info-hash, same as items.hash
  idx  INTEGER,  -- position in the torrent's file list, counting pad files
  path TEXT,     -- path inside the torrent, '/'-separated, e.g. 'Season 2/S02E01.mkv'
  size INTEGER,  -- bytes
  alt_id TEXT,           -- optional, searchable (e.g. an ISBN or IMDb id)
  alt_title TEXT,        -- optional, searchable; shown first in the result name
  alt_description TEXT   -- optional, stored only
);
```

`torrents2db.py` creates the `alt_*` columns (adding them to a `files` table made by an earlier version) but leaves them empty for you to fill in; re-indexing a torrent keeps the values already there. A file whose `alt_id` or `alt_title` matches is listed even when its torrent has a single file, e.g. `Gray Matter — Show.Complete › Season 2/S02E01.mkv`.

v2-only torrents are skipped, since a btih magnet link needs a v1 info-hash.

Enjoy

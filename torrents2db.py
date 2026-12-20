#!/usr/bin/env python3
"""Add the file lists of .torrent files to a database used by sqliteplugin.

    python3 torrents2db.py DATABASE TORRENT_OR_FOLDER [...]

Each torrent's files go into a `files` table (hash, idx, path, size, plus alt_id,
alt_title and alt_description for you to fill in), which lets
the plugin find, and link to, single files and folders inside torrents. `idx` is
the file's position in the torrent's file list, counting hidden pad files, which
is what the `so=` magnet parameter (BEP 53) refers to.

A torrent missing from the `items` table is added to it too, so this also builds
a database from scratch. Only the standard library is needed.
"""

import argparse
import datetime
import hashlib
import os
import sqlite3
import sys


def bdecode(data):
    """Decode bencoded bytes. Returns (value, raw bytes of the top-level 'info' value)."""
    info_span = []

    def decode(i, key=None):
        c = data[i:i + 1]
        if c == b'i':
            end = data.index(b'e', i)
            return int(data[i + 1:end]), end + 1
        if c == b'l':
            i, items = i + 1, []
            while data[i:i + 1] != b'e':
                v, i = decode(i)
                items.append(v)
            return items, i + 1
        if c == b'd':
            i, d = i + 1, {}
            while data[i:i + 1] != b'e':
                k, i = decode(i)
                start = i
                d[k], i = decode(i)
                if k == b'info' and key == 'root':
                    info_span[:] = [start, i]
            return d, i + 1
        if c.isdigit():
            colon = data.index(b':', i)
            end = colon + 1 + int(data[i:colon])
            return data[colon + 1:end], end
        raise ValueError("invalid bencoding at byte {}".format(i))

    value, _ = decode(0, 'root')
    return value, data[info_span[0]:info_span[1]] if info_span else None


def text(b):
    return b.decode('utf-8', errors='replace')


def read_torrent(path):
    """Returns (info_hash, name, creation_time, files) where files is [(idx, path, size, is_pad)]."""
    with open(path, 'rb') as f:
        meta, raw_info = bdecode(f.read())
    info = meta[b'info']
    if raw_info is None or (b'pieces' not in info and b'meta version' in info):
        raise ValueError("v2-only torrent (no v1 info-hash), not supported")
    name = text(info.get(b'name.utf-8', info[b'name']))
    if b'files' in info:
        files = []
        for idx, f in enumerate(info[b'files']):
            parts = f.get(b'path.utf-8', f[b'path'])
            is_pad = b'p' in f.get(b'attr', b'') or (parts and parts[-1].startswith(b'.pad'))
            files.append((idx, '/'.join(text(p) for p in parts), f[b'length'], is_pad))
    else:
        files = [(0, name, info[b'length'], False)]
    created = meta.get(b'creation date')
    return hashlib.sha1(raw_info).hexdigest(), name, created, files


ALT_COLUMNS = ('alt_id', 'alt_title', 'alt_description')


def setup_db(con):
    con.executescript("""
        CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, hash TEXT, title TEXT, dt TEXT,
                                          cat TEXT, size INTEGER, ext_id TEXT, imdb TEXT);
        CREATE TABLE IF NOT EXISTS files (hash TEXT, idx INTEGER, path TEXT, size INTEGER,
                                          alt_id TEXT, alt_title TEXT, alt_description TEXT);
        CREATE INDEX IF NOT EXISTS items_hash ON items(hash);
        CREATE INDEX IF NOT EXISTS files_hash ON files(hash);
    """)
    # Upgrade files tables made by earlier versions.
    columns = {row[1] for row in con.execute("PRAGMA table_info(files)")}
    for column in ALT_COLUMNS:
        if column not in columns:
            con.execute("ALTER TABLE files ADD COLUMN {} TEXT".format(column))


def add_torrent(con, path, category):
    info_hash, name, created, files = read_torrent(path)
    # Keep the hash spelled as the items table has it, so the plugin can join on it.
    row = con.execute("SELECT hash FROM items WHERE lower(hash) = ?", (info_hash,)).fetchone()
    if row:
        info_hash = row[0]
    else:
        when = created if isinstance(created, int) else int(os.path.getmtime(path))
        dt = datetime.datetime.fromtimestamp(when).strftime('%Y-%m-%d %H:%M:%S')
        size = sum(size for _, _, size, is_pad in files if not is_pad)
        con.execute("INSERT INTO items (hash, title, dt, cat, size) VALUES (?, ?, ?, ?, ?)",
                    (info_hash, name, dt, category, size))
    # Re-indexing a torrent keeps the alt_* values already filled in for its files.
    alt = {row[0]: row[1:] for row in con.execute(
        "SELECT idx, alt_id, alt_title, alt_description FROM files WHERE hash = ?", (info_hash,))}
    con.execute("DELETE FROM files WHERE hash = ?", (info_hash,))
    con.executemany("INSERT INTO files (hash, idx, path, size, alt_id, alt_title, alt_description)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [(info_hash, idx, p, size) + alt.get(idx, (None, None, None))
                     for idx, p, size, is_pad in files if not is_pad])
    return name, len(files)


def torrent_paths(paths):
    for p in paths:
        if os.path.isdir(p):
            for root, _, names in os.walk(p):
                yield from (os.path.join(root, n) for n in sorted(names) if n.lower().endswith('.torrent'))
        else:
            yield p


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('database', help="SQLite database (created if missing)")
    parser.add_argument('torrents', nargs='+', help=".torrent files or folders containing them")
    parser.add_argument('--category', default='other', help="category for torrents added to items (default: other)")
    args = parser.parse_args()

    con = sqlite3.connect(args.database)
    setup_db(con)
    added = failed = 0
    for path in torrent_paths(args.torrents):
        try:
            name, count = add_torrent(con, path, args.category)
            added += 1
            print("{} ({} files)".format(name, count))
        except Exception as e:
            failed += 1
            print("skipped {}: {}".format(path, e), file=sys.stderr)
    con.commit()
    con.close()
    print("{} torrents indexed, {} skipped".format(added, failed))


if __name__ == '__main__':
    main()

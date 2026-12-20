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

Enjoy

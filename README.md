# OpenCode Conversation Editor

A small Flask app for reading and editing the conversations in an OpenCode SQLite database.

AI usage disclosure : Very Low (some css)

## Possible use cases

-Editing the response of the ai to be *more desirable* **cough cough..** ***Jailbreaking***  
-Giving AI an identity crisis

## Requirements

-Python 3.10 or newer
-Flask
-Microsoft Edge WebView2 Runtime on Windows

## Running

-Open a terminal in this folder.
-Install Flask with `pip install -r requirements.txt`.
-Run `python main.py`.

The editor opens in a desktop window and loads `~/.local/share/opencode/opencode.db`.

To open a different database, pass its path:

```
python main.py "path/to/opencode.db"
```

## Features

-Browse and search conversations.
-Edit a conversation title.
-Edit the text of a part, or its raw JSON.
-Edit a message's raw JSON.
-Delete a part, or a message and all of its parts.
-Back up the database to a timestamped file next to the original.

## Files

-`main.py` starts the server and opens the window.
-`app.py` handles the routes and forms.
-`database.py` reads and writes SQLite.
-`templates/editor.html` is the page.

## Backups

The editor writes straight to the database file. Click Back up before making changes.

The copy is saved next to the database as `opencode.db.backup-<timestamp>`.

#!/bin/sh
# In place of Qt's QtWebEngineProcess in the Linux program: the process that
# draws the window's pages, told where the program's own libraries are.
# launch.py keeps them from every other program prosediff runs.
folder=${0%/*}
export LD_LIBRARY_PATH="$folder/../../.."
exec "$folder/QtWebEngineProcess.program" "$@"

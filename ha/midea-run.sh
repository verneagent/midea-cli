#!/bin/sh
# midea control bridge wrapper — sets HOME so midea.py finds ~/.midea-session,
# then execs midea.py with the given argv (from HA shell_command).
export HOME=/config
exec /config/midea-venv/bin/python /config/midea/midea.py "$@"

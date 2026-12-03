#!/bin/sh
# Install the destructive guard release: sudo install-root.sh <tag> <sha> | --uninstall (see install_root.py)
exec /usr/bin/python3 -I -S "$(cd "$(dirname "$0")" && pwd -P)/install_root.py" "$@"

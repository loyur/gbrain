#!/bin/bash
# Shim — canonical version at skills/rainevo/heal/system_heal.sh
exec bash "$(dirname "$0")/../skills/rainevo/heal/system_heal.sh" "$@"

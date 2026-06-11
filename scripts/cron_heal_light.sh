#!/bin/bash
# Shim — canonical version at skills/rainevo/heal/cron_heal_light.sh
exec bash "$(dirname "$0")/../skills/rainevo/heal/cron_heal_light.sh" "$@"

#!/bin/bash
cd "$(dirname "$0")"
/bin/bash ./install.sh
status=$?
echo
echo "Press Return to close this window."
read -r _
exit "$status"

#!/bin/zsh
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, You can obtain one at
# https://mozilla.org/MPL/2.0/.
#
# LTX Extend Edit: installs the LTX worker where the Resolve script looks for it, and the Resolve script
# (cvt_ltx_extend_edit_vX.YY.py) when it is in this folder, as in the public download. In CVT Templates the
# script is one folder up and is installed with cvt_install_vX.YY.py instead.
# Needs the LTX runtime and model from LTX Inpaint Still, Inpaint Video or Alpha Gen (their Setup).
set -e
here="${0:A:h}"
dest="$HOME/Library/Application Support/Creative Video Tips/LTX Extend Edit"
scripts="$HOME/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility"
script=( "$here"/cvt_ltx_extend_edit_v<->.<->.py(N.On) )
if (( ${#script} )); then
  mkdir -p "$scripts"
  rm -f "$scripts"/cvt_ltx_extend_edit_v<->.<->.py(N)
  cp "$script[1]" "$scripts/"
  echo "Script installed: $scripts/${script[1]:t}"
fi
mkdir -p "$dest"
rm -rf "$dest/worker"
rsync -a --exclude __pycache__ --exclude tests "$here/worker/" "$dest/worker/"
cp "$here/LICENSE" "$here/NOTICE" "$dest/"
chmod -R u+rwX,go+rX "$dest"
echo "LTX Extend Edit worker installed in $dest/worker"
for conf in ltx-inpaint-video ltx-inpaint-still ltx-alphagen; do
  if [[ -f "$HOME/.config/$conf/config.conf" ]] && grep -q '^ltx_python=' "$HOME/.config/$conf/config.conf"; then
    echo "LTX runtime found ($conf)."
    exit 0
  fi
done
echo "No LTX runtime found: run the Setup of LTX Inpaint Still or LTX Inpaint Video first."
exit 1

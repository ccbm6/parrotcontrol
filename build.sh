#!/bin/bash
set -e
V=1.0.0
P=build/parrot-control_${V}_all
rm -rf build dist; mkdir -p $P/DEBIAN $P/usr/bin $P/usr/share/applications dist
install -m755 src/parrot_control.py $P/usr/bin/parrot-control
cat > $P/DEBIAN/control << CTL
Package: parrot-control
Version: $V
Section: utils
Priority: optional
Architecture: all
Depends: python3, python3-gi, gir1.2-gtk-3.0, x11-xserver-utils, policykit-1 | pkexec
Recommends: dconf-cli, git
Maintainer: Parrot Control <noreply@example.com>
Description: مركز تحكم باروت - ضبط سطح المكتب والشاشة والنسخ الاحتياطي والتنظيف
CTL
cat > $P/usr/share/applications/parrot-control.desktop << DSK
[Desktop Entry]
Type=Application
Name=Parrot Control
Name[ar]=مركز تحكم باروت
Exec=parrot-control
Icon=preferences-system
Categories=Settings;System;
DSK
dpkg-deb --build --root-owner-group $P dist/parrot-control_${V}_all.deb
ls -lh dist

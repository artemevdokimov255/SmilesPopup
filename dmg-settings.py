"""Finder layout for the SmilesPopup installation disk image."""

files = [defines["app"]]  # Provided by dmgbuild's -D option.
symlinks = {"Applications": "/Applications"}
format = "UDZO"
window_rect = ((200, 160), (480, 240))
icon_size = 96
icon_locations = {"SmilesPopup.app": (120, 112), "Applications": (360, 112)}

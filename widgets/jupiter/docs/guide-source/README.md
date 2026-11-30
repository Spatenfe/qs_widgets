Source of `../jupiter-widget-guide.png`: `shot.png` (the bar and popup, hovered on an empty workspace)
annotated by `guide.html`. Arrow ends are given in `shot.png` pixels. To regenerate:

    chromium --headless=new --hide-scrollbars --force-device-scale-factor=1 --window-size=1800,760 \
        --screenshot="$PWD/../jupiter-widget-guide.png" "file://$PWD/guide.html"

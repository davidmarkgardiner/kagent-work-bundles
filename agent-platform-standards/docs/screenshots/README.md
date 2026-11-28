# Docs site screenshots

The home page of the built docs site at 1280x900, served on 127.0.0.1 only (this machine) and taken with headless
Chromium by
[`tools/site/screenshot_site.py`](../../tools/site/README.md#screenshots). The record of how they were made is
[`site-screenshots.json`](site-screenshots.json); a test fails when `palette.css` or an image has changed since.

The search box and its "Search" placeholder can be seen in both images, at the right of the header. Material for MkDocs
hides search on a page opened as a file, which is why the shots are of the served site.

## Light

![The home page in light: a red bar over a white header with a search box, black text and blue links](site-light.png)

## Dark

![The home page in dark: a red bar over a dark grey header with a search box, off-white text and underlined links](site-dark.png)

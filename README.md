# Ratings Map

A world map of football player ratings by matchday, filtered by region and age.

- `server.py` runs the map on your own machine and fetches any day on request: `python server.py`, then open http://127.0.0.1:8765.
- `build_site.py` and `.github/workflows/update.yml` build the public site: an hourly job saves today's and yesterday's ratings and publishes the `web/` folder to the `gh-pages` branch.
- `leagues.json` is the list of competitions checked. Add one with the id from its FotMob league URL.

Ratings are read from FotMob's public match pages and belong to FotMob. Python 3.9+, nothing to install.

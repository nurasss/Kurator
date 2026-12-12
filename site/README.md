# Kurator developer guide

Open `index.html` directly in a browser or serve this directory as static files.
Keep `style.css`, `guide.js` and `samples.js` next to the HTML file. No build,
network access or backend is required for the interactive explorer.

From the repository root, run `uv run --locked python site/snapshot.py` after
changing either bundled example. The script validates both manifests strictly
and recomputes schema estimates with the Kurator token estimator. Review the
generated public data before publishing. The sample is a static tool inspector
and does not execute HTTP requests.

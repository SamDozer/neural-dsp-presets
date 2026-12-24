# Neural DSP Presets - Sorted (Archetype, Nolly X, Plini, Gojira X, Petrucci X, Misha, Fortin, Soldano & more)

Free, de-duplicated **Neural DSP plugin presets** (1,128) for **Archetype: Nolly X, Plini, Gojira X, John Petrucci X, Misha Mansoor X, Cory Wong X, Tim Henson X, Tosin Abasi, Mateus Asato X, John Mayer X, Rabea Massaad X, Fortin Nameless, Soldano SLO-100, Parallax, Darkglass Ultra, Mesa Boogie Mark IIC+**, sorted into **clean / crunch / distortion / acoustic / band tones** (Alice in Chains, Dream Theater, Tool, Periphery, Meshuggah, Metallica, Deftones, Mastodon...). Good for djent, prog metal, post-metal, sludge, metalcore, blues, funk, ambient and clean tones. Also includes **Python tools to parse the Neural DSP preset file format and classify tones automatically**, and a downloader for Neural DSP forum threads.

**Find a tone:** download the repo and open `index.html` in a browser. It searches by name, plugin, band, gain, effect and plugin version, and works offline.

Searchable index: [`presets_index.json`](presets_index.json) / [`presets_index.csv`](presets_index.csv) - how the tones are detected: [`docs/HOW_IT_WORKS.md`](docs/HOW_IT_WORKS.md)

A personal collection of Neural DSP plugin presets (Archetype series, Fortin, Soldano, Parallax, Darkglass, Mesa and more), de-duplicated and sorted so they are easy to browse.

## Original or X

Many Neural DSP plugins have an original version and a newer X version, which save presets differently.

- X presets do not load in the original plugin. They are in folders ending in X, such as `Archetype Gojira X`.
- Original presets do load in the X plugin, which converts them. This was checked in Nolly X and Petrucci X.

The search page says which presets need the X version.

## Layout

Each product has its own folder, sorted into:

- `Clean/` – clean tones
- `Crunch/` – edge-of-breakup and light to medium drive
- `Distortion/` – high-gain rhythm and lead tones
- `Acoustic/` – piezo / acoustic tones (where present)
- `Bands/<band>/` – tones named after a band or song, 93 folders so far (Alice in Chains, Dream Theater, Opeth, Tool, Pink Floyd…)
- `Special FX/` – synth sounds and pitch-shift utilities (Rabea and Gojira)
- `Unsorted/` – four presets from other plugins whose settings the tool cannot read

`Other plugins/` holds presets for the non-Archetype plugins, sorted the same way.

## How the sorting works

The tool reads which amp is active, its gain, and which pedals are on, with a separate description for each plugin. The author's own tags and clear words in the preset name ("clean", "crunch", "djent") come first. Band folders come from names only.

On presets it was not trained on, it picks the right one of three levels 81% of the time, and confuses clean with high-gain about 1% of the time. Crunch is the fuzziest. The scores for each preset are in the index.

Looking for shimmer, synth, tremolo or ambient sounds? See [browse by effect](docs/BROWSE_BY_EFFECT.md).

## Where they come from

Presets shared by the community on the Neural DSP forum and elsewhere, plus selected presets collections. All credit belongs to the original authors (file names often include the author). Presets embed the author's original save path inside the file; that is normal for this format.

If you are an author or rights holder and want something removed, open an issue and it will be taken down.

Not affiliated with Neural DSP.

## Install

Copy the `.xml` files into the plugin's `User` preset folder (e.g. `C:\ProgramData\Neural DSP\<plugin>\User`).

Presets are shared exactly as their authors made them, so some are much louder than others. The search page shows the measured level of most of them. Some also name a cabinet file that only the author has; six are silent until you pick another cabinet.

## Tools

| Tool | What it does |
|---|---|
| [`tools/neuraldsp_presets.py`](tools/neuraldsp_presets.py) | `analyze`, `sort`, `index`, `correct`, `train`: reads the binary preset files, scores them clean or distorted, sorts them into folders, sets duplicates aside, and can be retrained on your own library |
| [`tools/download_presets.py`](tools/download_presets.py) | downloads all attachments and public Drive links from a Neural DSP forum (Discourse) thread |

```bash
python tools/neuraldsp_presets.py analyze "Archetype Nolly X"
python tools/neuraldsp_presets.py sort "Archetype Nolly X"      # dry run, add --apply to move files
python tools/download_presets.py 31 nolly_presets
```

See [`docs/HOW_IT_WORKS.md`](docs/HOW_IT_WORKS.md) for how the detection works and how accurate it is, and [`THIRD_PARTY.md`](THIRD_PARTY.md) for other sources.

## License

The tools and docs in this repo are MIT licensed (see [`LICENSE`](LICENSE)). The presets are not: they belong to their authors, as listed in [`THIRD_PARTY.md`](THIRD_PARTY.md).

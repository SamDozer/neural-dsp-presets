# How the tones are detected

Neural DSP presets are saved with the extension `.xml`, but almost all of them are binary. They are [JUCE ValueTree](https://docs.juce.com/master/classValueTree.html) streams: a tree of named nodes, each with typed properties. `tools/neuraldsp_presets.py` parses that format directly, using only the Python standard library.

## File format

A node is stored as its type name, a property count, the properties (name, then a length-prefixed typed value), a child count, and the children. Two layouts sit on top of that:

| Layout | Plugins | Where the settings are |
|---|---|---|
| old | original Archetypes, Parallax, Mesa, Darkglass | flat `PARAM` nodes with an `id` and a 64-bit float `value` |
| new | "X" plugins, John Mayer, Mateus Asato, Soldano X | nested nodes such as `ampParameters` > `cleanAmp`, values stored as text |

A few old presets (Fortin Nameless, Fortin NTS, Darkglass Ultra) are plain-text XML.

The parser was run on 3,813 binary presets, including the factory and artist presets that ship with the plugins. It read all of them to the last byte with no errors.

## Which amp is active

`selectedAmp` (new) or `ampType` (old) gives a slot number. What the slot means depends on the plugin:

| Plugin | Slot 0 | Slot 1 | Slot 2 | Slot 3 |
|---|---|---|---|---|
| Abasi, Gojira, Misha Mansoor | clean | rhythm | lead | |
| Nolly | clean | crunch | rhythm | lead |
| Plini, Rabea, Mateus Asato | clean | crunch | lead | |
| Petrucci | piezo | clean | rhythm | lead |
| Cory Wong | funk | clean | snob | |
| Tim Henson | acoustic | rhythm | lead | |
| John Mayer | vibroverb | dumble | twoRock | threeInOne |

The table was checked against the presets themselves: in each slot, the amp whose knobs authors changed most is the one listed. An earlier version of this page said slot 0 is always the clean amp. That was wrong for the last four rows.

## The score

A small logistic regression turns these settings into a score from 0 (clean) to 1 (distorted):

- the active amp and its gain knob, with extra weight for gain above 0.6
- drive, overdrive and fuzz pedals that are on, and how far they are turned up
- clean boosts (Katana, Boost, Grind), weighted separately from dirt pedals
- input gain, and a few channel switches such as Cory Wong's snob drive

Pedals inside a bypassed pedal section are ignored. The weights are in `tools/clean_distortion_model.json`.

## From score to folder

The first rule that applies wins:

1. A band or song in the preset name: `Bands/<band>` (patterns in `tools/bands.json`).
2. Petrucci's piezo amp, or "acoustic" or "nylon" in the name: `Acoustic`.
3. The author's tags. Misha Mansoor X and John Mayer X presets often carry `Clean`, `High-Gain`, `Overdriven` or `Crunch`.
4. Clear words in the name, such as "clean", "djent" or "crunch". A preset called "clean" that scores 0.98 or more is treated as distorted.
5. The score. Between 0.4 and 0.6 it is close to a coin flip, so a preset that is already in a folder stays there.

Crunch counts as distortion.

The amp table covers the 12 Archetype families and Fortin Nameless. Presets for other plugins are sorted by name, or by hand.

## Accuracy

The labels come from 1,078 different presets whose tags or names say clean or distorted. Accuracy is measured with 10-fold cross-validation, keeping presets from the same pack in the same fold, so each preset is scored by a model that never saw it.

| Plugin | Labelled presets | Previous version | Current |
|---|---|---|---|
| All | 1078 | 82.2% | 90.9% |
| Abasi | 21 | 76.2% | 90.5% |
| Cory Wong | 50 | 70.0% | 94.0% |
| Fortin Nameless | 66 | 93.9% | 97.0% |
| Gojira | 79 | 81.0% | 98.7% |
| John Mayer | 218 | 83.9% | 85.3% |
| Mateus Asato | 51 | 88.2% | 92.2% |
| Misha Mansoor | 208 | 90.9% | 92.3% |
| Nolly | 166 | 87.3% | 93.4% |
| Petrucci | 45 | 64.4% | 88.9% |
| Plini | 73 | 71.2% | 79.5% |
| Rabea | 56 | 71.4% | 94.6% |
| Tim Henson | 45 | 57.8% | 91.1% |

The previous version used hand-written rules, scored here on the same presets. It misread some amp slots and did not see several drive pedals.

Two limits apply. Labels are what authors wrote, and some are jokes or genre names, so part of the error is in the labels. The features were adjusted once after looking at these results, so the figures may be slightly optimistic. Nobody has listened to every preset.

## Commands

```bash
python tools/neuraldsp_presets.py analyze "Archetype Nolly"          # table and analysis.csv
python tools/neuraldsp_presets.py sort    "Archetype Nolly"          # dry run
python tools/neuraldsp_presets.py sort    "Archetype Nolly" --apply  # move files, set duplicates aside
python tools/neuraldsp_presets.py index   .                          # rebuild presets_index.*
python tools/neuraldsp_presets.py train   "C:/ProgramData/Neural DSP" # refit on your own library
```

Duplicates are found by hashing the settings without the name, so renamed copies are caught.

## Downloading from the Neural DSP forum

`tools/download_presets.py <topic_id> [folder]` uses the forum's public Discourse JSON API: it lists a thread's posts, finds attachment links (`/uploads/...`) and public Google Drive file/folder links, and saves them under their original names. It is parallel, resumable, and writes anything it could not fetch (Mega, MediaFire, WeTransfer, Dropbox pages that need a browser) to `NOT_DOWNLOADED.txt`.

```bash
python tools/download_presets.py 31 nolly_presets    # topic id = number in the thread URL
```

Be polite to the server (the script already throttles) and respect the authors' wishes.

## Cross-check against another parser

The parsing was cross-checked with [headdirt/ndsp_preset_tool](https://github.com/headdirt/ndsp_preset_tool) (GPL-3.0, a read/diff/edit library) in an earlier version of this repo (1,110 presets), using the previous parser:

- Both parsers agree on the layout of every file they can read: 711 legacy and 389 modern.
- Where both expose the active amp slot, they agree on all 358 modern presets; the slot is available in 1,024 (tool) vs 1,026 (this repo's parser) files.

That tool can also edit presets, for example `ndsp_preset.py set preset.xml rhythmAmp.rhythmGain=0.55`. No preset here was edited.

## Output levels vary a lot

Reading the `outputGain` setting with ndsp_preset_tool across the collection (737 presets expose it): it ranges from -16.8 dB to +15.2 dB (median 0 dB), with 69 presets above +6 dB and 76 below -6 dB. Within a single product the spread is roughly 12-29 dB. Preset level also depends on gain, EQ and cab, so don't expect matched loudness - turn the plugin's output down if a preset is much louder than the rest. No preset in this repo was modified.

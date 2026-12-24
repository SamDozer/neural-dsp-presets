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

## Every plugin is described separately

The same knob means different things on different plugins, so `tools/plugins.json` holds one entry per plugin: which amp sits in which slot, its gain knob and switches, its drive pedals, and its effects with the units of each length knob. Pedal roles and names come from the official manuals, linked in that file.

| Plugin | Amps by slot | Drive pedals (file names) | Effects read | Counts as ambient from |
|---|---|---|---|---|
| Abasi | clean / rhythm / lead | drive | Reverb, Delay | mix 0.32, decay 4 s |
| Cory Wong | funk / clean / snob | bigRig, tuber, pedal4, pedal5 | The Wash (reverb), Delay-y-y (delay), The 80s (chorus), Postal Service (envelope filter), Wah | mix 0.25, decay 42% of the knob |
| Fortin Nameless | nameless | grind, hexDrive, ts, booster | Reverb, Delay | mix 0.41, decay 4 s |
| Gojira | clean / rhythm / lead | od, drt, pedal2, pedal3 | REV (reverb), DLY (delay), CHR (chorus), PHSR (phaser), WOW (pitch shifter), OCT (octaver), DRT (distortion) | mix 0.28, decay 4 s (old) or 38% of the knob (X) |
| John Mayer | vibroverb / dumble / twoRock / threeInOne | overdrive, centaur, katana | Studio Verb (reverb), Spring Reverb, Delay, Millipede Delay (slapback), Tremolo, Envelope filter | mix 0.28, decay 3 s |
| Mateus Asato | clean / crunch / lead | drive1, drive2 | Reverb, Delay, Mod (modulation) | mix 0.35, decay 3 s |
| Misha Mansoor | clean / rhythm / lead | drive, dist | Reverb, Stereo Delay (delay), Pre Delay (delay), Modulation, Chaos (distortion), Octaver, Glitch, Laser | mix 0.32, decay 50% of the knob |
| Nolly | clean / crunch / rhythm / lead | overdrive1, overdrive2, drive, drive2 | Reverb, Delay-2 (delay), Delay-1 (delay) | mix 0.27, decay 4 s |
| Petrucci | piezo / clean / rhythm / lead | overdrive, drive | Reverb, Delay, Rack Chorus (chorus), Chorus, Flanger, Phaser, Wah | mix 0.20, decay 58% of the knob |
| Plini | clean / crunch / lead | drive, overDrivePedal | Reverb, Delay, Pre Delay (delay), Chorus, Octaver | mix 0.27, decay 4 s |
| Rabea | clean / crunch / lead | overdrive, fuzz | Aeons (reverb), Atlas (delay), Colossus (fuzz), Chaos Bed (octaver), Overlord (synth) | mix 0.23, decay 69% of the knob |
| Tim Henson | acoustic / rhythm / lead | overdrive, boost, drive1, drive2, drive | Reverb, Delay, Chorus, Multivoicer (harmonizer) | mix 0.33, decay 53% of the knob |

Slot order was checked against the presets: in each slot, the amp whose knobs authors changed most is the one listed. An earlier version of this page said slot 0 is always the clean amp. That was wrong for Petrucci, Cory Wong, Tim Henson and John Mayer.

A pedal counts only if its own switch is on and its section is not bypassed. This matters most on Rabea X: the synth's own switches are on in nearly every file, but the synth section is enabled in only 29% of the presets checked.

## Clean, Crunch or Distortion

Two logistic regressions score each preset: how likely it is to be dirtier than clean, and how likely it is to be past crunch. Below the first is `Clean`, between them is `Crunch`, above the second is `Distortion`. The inputs are:

- the active amp, its gain knob and its master volume
- each drive, distortion, fuzz and boost pedal, with its own weight per plugin for being on and for its amount
- amp switches such as Misha's clean boost, the Dumble-style amp's FET input and Cory Wong's snob drive
- input gain

The first rule that applies wins:

1. A band or song in the preset name: `Bands/<band>` (patterns in `tools/bands.json`).
2. Rabea's synth mixed in at half or more, and pitch-shift utilities: `Special FX`.
3. Petrucci's piezo amp, or "acoustic" or "nylon" in the name: `Acoustic`.
4. A correction made by ear.
5. The author's tags (`Clean`, `Crunch`, `Edge Of Breakup`, `High-Gain`), found in Misha Mansoor X and John Mayer X presets.
6. Clear words in the name, such as "clean", "crunch" or "djent".
7. The two scores.

Presets for plugins outside the table are sorted by name, or by hand.

## Effects

The index lists the effects each preset uses, plus traits such as `shimmer`, `freeze`, `arpeggiator`, `slapback` and `ambient`. [`BROWSE_BY_EFFECT.md`](BROWSE_BY_EFFECT.md) turns the less common ones into lists.

`ambient` is relative to the plugin. A reverb qualifies when its mix is at or above that plugin's median and its decay is in the longest 40% (or 4 seconds, whichever is lower), so a wet John Mayer preset is not held to Misha Mansoor's standard. Shimmer and freeze also qualify.

Misha Mansoor X and John Mayer X authors tag their own presets, which gives a check:

- Presets tagged `Reverb` or `Delay`: 96% to 99% were detected.
- Presets called ambient here: 75% (Misha) and 77% (Mayer) carry the `Atmospheric` tag. About half of all `Atmospheric` presets are found this way (47% and 60%).
- `Modulated` is weaker: 65% to 67% found.

Many more presets have some reverb than are tagged `Reverb`, because authors tag it when it stands out.

## Accuracy

The labels come from 1,129 different presets whose tags or names say clean, crunch or distorted. The figures use 10-fold cross-validation, keeping presets from the same pack in the same fold, so each preset is scored by a model that never saw it.

| Plugin | Presets | Right level | Clean and high-gain mixed up | Crunch found | Crunch calls right |
|---|---|---|---|---|---|
| All | 1129 | 81% | 13 | 190 of 302 | 190 of 282 |
| Abasi | 25 | 80% | 1 | 2 of 5 | 2 of 3 |
| Mateus Asato | 59 | 73% | 0 | 11 of 19 | 11 of 19 |
| Cory Wong | 57 | 77% | 1 | 6 of 13 | 6 of 11 |
| Gojira | 84 | 95% | 2 | 10 of 11 | 10 of 11 |
| Tim Henson | 45 | 89% | 0 | 3 of 6 | 3 of 5 |
| John Mayer | 229 | 71% | 2 | 71 of 107 | 71 of 99 |
| Misha Mansoor | 196 | 80% | 3 | 20 of 39 | 20 of 38 |
| Fortin Nameless | 72 | 83% | 0 | 10 of 15 | 10 of 17 |
| Nolly | 171 | 89% | 0 | 18 of 28 | 18 of 27 |
| Petrucci | 54 | 70% | 3 | 8 of 16 | 8 of 13 |
| Plini | 78 | 82% | 0 | 22 of 31 | 22 of 27 |
| Rabea | 59 | 88% | 1 | 9 of 12 | 9 of 12 |

Crunch is the hard one, since it is a matter of degree and of picking strength. About a third of crunch presets land next door in Clean or Distortion. Clean and high-gain are rarely confused.

## How the detector improved

1. **Hand-written rules on guessed bytes.** The first version searched the files for text patterns and used fixed thresholds. It scored 82.2% on a two-way clean/distorted test (1,078 labelled presets).
2. **An exact parser.** Reading the format properly showed that several amp slots were wrong and that some pedals, including Petrucci's and Nolly X's overdrives, were never read.
3. **A trained model.** With the right inputs, a small logistic regression scored 90.9% on the same test, on held-out presets.
4. **Three levels.** Adding crunch makes the task harder, so the 81% above is not comparable with the 90.9%.
5. **One entry per plugin.** Giving each pedal its own weight moved the three-way result only slightly, from 79.7% to 80.2% in a side-by-side test. Section bypass and units made a bigger difference to the effects than to the gain level.

What did not help, or is still open: the labels are what authors wrote, and some are jokes or genre names. Plini has few labelled high-gain presets on its crunch amp, so some heavier Plini tones may be filed as Crunch. Nobody has listened to every preset. The next step is to measure the distortion itself through the plugins, as [neuraldsp-preset-generator](https://github.com/YoavBZ/neuraldsp-preset-generator/blob/main/docs/clean-start-breakup-results.md) does for Morgan and Tone King.

## Commands

```bash
python tools/neuraldsp_presets.py analyze "Archetype Nolly"          # table and analysis.csv
python tools/neuraldsp_presets.py sort    "Archetype Nolly"          # dry run
python tools/neuraldsp_presets.py sort    "Archetype Nolly" --apply  # move files, set duplicates aside
python tools/neuraldsp_presets.py index   .                          # rebuild the index and BROWSE_BY_EFFECT.md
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

## Checks through the real plugins

Some things cannot be read from a file, so presets were also played through the plugins with [pedalboard](https://github.com/spotify/pedalboard), a Python plugin host. The test signal was 5.5 seconds of chords and single notes from [neuraldsp-preset-generator](https://github.com/YoavBZ/neuraldsp-preset-generator/tree/main/samples/riffs) (guitar recordings under CC BY 4.0; see its NOTICE).

**Loading.** Matching presets set the plugin's knobs as saved. X presets in the original Gojira, Plini and Nolly plugins all produced the same default sound, so they do not load there. In the other direction, an original preset opened in Nolly X had its amp, gain and EQ converted.

**Loudness.** 747 preset files were measured in LUFS, a scale for perceived loudness. The typical preset sits near -14, and the range runs from -46 to +14. Presets that appear in two folders were measured twice and agreed within 0.11 dB. The results are in `tools/loudness.json`, stored with the output knob at zero.

**A trap worth knowing.** The first render after loading a preset can be silent or wrong, because the plugin loads cabinet files in the background. Render again until two results agree.

Not measured: original presets for Cory Wong, Petrucci, Tim Henson, Rabea and Fortin Nameless, and X presets for Gojira and Plini, because the matching plugin was not installed. No preset in this repo was changed.

## Corrections by ear

69 presets are too close to call from their settings. On the search page, tick "Only presets that need your ears", play each one, and press what you hear. Then:

```bash
python tools/neuraldsp_presets.py correct corrections.json
python tools/neuraldsp_presets.py sort "Archetype Nolly" --apply
python tools/neuraldsp_presets.py index .
```

Corrections override the settings, are used the next time the model is trained, and stay attached if a preset is renamed or its output level changes.

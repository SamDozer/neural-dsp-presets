#!/usr/bin/env python3
"""Read, classify and sort Neural DSP presets. Python 3.9+, standard library only.

  python neuraldsp_presets.py analyze <folder>          print each preset's class, write analysis.csv
  python neuraldsp_presets.py sort <folder>             dry run
  python neuraldsp_presets.py sort <folder> --apply     move files, set duplicates aside
  python neuraldsp_presets.py index <repo folder>       rebuild the index, search page and BROWSE_BY_EFFECT.md
  python neuraldsp_presets.py correct <corrections.json>  remember what you heard (from the search page)
  python neuraldsp_presets.py train <folder> [...]      refit the model on your own library

How it decides is described in docs/HOW_IT_WORKS.md.
"""
import collections, csv, hashlib, json, math, os, re, shutil, struct, sys, urllib.parse
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "model.json")
CORRECTIONS = os.path.join(HERE, "corrections.json")       # preset id -> level, set by ear
LOUDNESS = os.path.join(HERE, "loudness.json")             # preset id -> LUFS, measured through the plugin
LEVELS = ("Clean", "Crunch", "Distortion")


def _optional(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf8") as fh:
        return json.load(fh)


def preset_id(F):
    """Stays the same when a preset is renamed, moved, or turned up or down."""
    return F["id"]


# ---------------------------------------------------------------- file format
class _Reader:
    """JUCE ValueTree binary stream."""

    def __init__(self, data):
        self.d, self.i = data, 0

    def take(self, n):
        if self.i + n > len(self.d):
            raise ValueError("unexpected end of file")
        self.i += n
        return self.d[self.i - n:self.i]

    def cint(self):
        head = self.take(1)[0]
        if head & 0x7F > 4:
            raise ValueError("not a ValueTree file")
        v = int.from_bytes(self.take(head & 0x7F), "little")
        return -v if head & 0x80 else v

    def text(self):
        j = self.d.index(b"\0", self.i)
        s = self.d[self.i:j].decode("utf8", "replace")
        self.i = j + 1
        return s

    def value(self):
        n = self.cint()
        if n <= 0:
            return None
        raw = self.take(n)
        t, p = raw[0], raw[1:]
        if t == 1:
            return struct.unpack("<i", p[:4])[0]
        if t in (2, 3):
            return t == 2
        if t == 4:
            return struct.unpack("<d", p[:8])[0]
        if t == 5:
            return p.rstrip(b"\0").decode("utf8", "replace")
        if t == 6:
            return struct.unpack("<q", p[:8])[0]
        if t == 7:
            r = _Reader(p)
            return [r.value() for _ in range(r.cint())]
        return p

    def node(self):
        n = {"type": self.text(), "props": {}, "kids": []}
        for _ in range(self.cint()):
            k = self.text()
            n["props"][k] = self.value()
        for _ in range(self.cint()):
            n["kids"].append(self.node())
        return n


def load(path):
    """Return the preset as a tree of {type, props, kids}. Raises ValueError if it is not a preset."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data.lstrip()[:5] == b"<?xml":
        def conv(e):
            return {"type": e.tag, "props": dict(e.attrib), "kids": [conv(c) for c in e]}
        try:
            return conv(ET.fromstring(data.strip()))
        except ET.ParseError as e:
            raise ValueError(f"damaged XML: {e}")
    return _Reader(data).node()


# ---------------------------------------------------------------- settings
# plugins.json describes every plugin separately: its amps by slot, gain knobs, switches, pedals and effects.
with open(os.path.join(HERE, "plugins.json"), encoding="utf8") as _fh:
    PLUGINS = json.load(_fh)
FAMILY = {root: fam for fam, p in PLUGINS.items() for root in p["formats"]}
IDENTITY = {"name", "isFavorite", "presetNameProp", "presetPathProp", "presetUIDProp", "editorSize", "version", "presetVersionProp"}


OUTPUT = ("outputGain", "output_gain")


def num(x):
    if isinstance(x, (bool, int, float)):
        return float(x)
    if x in ("true", "false"):
        return float(x == "true")
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def features(path):
    """Sound-relevant settings of one preset."""
    tree = load(path)
    kv, off, tags, state = {}, set(), [], {"amp_off": False}

    def walk(nd, on=True):
        p = nd["props"]
        if nd["type"] == "PARAM":
            kv[re.sub(r"ID$", "", str(p.get("id")))] = p.get("value")
            return
        if nd["type"] == "tag":
            tags.append(p.get("value"))
            return
        if num(p.get("sectionActive")) == 0:                # a whole section can be bypassed while its pedals stay "on"
            on = False
            state["amp_off"] |= nd["type"] == "ampParameters"
        for k, v in p.items():
            kv.setdefault(k, v)
            if not on:
                off.add(k)
        for k in nd["kids"]:
            walk(k, on)

    walk(tree)
    settings = sorted((k, str(v)) for k, v in kv.items() if k not in IDENTITY)
    root = tree["props"]
    F = dict(type=tree["type"], name=root.get("name") or root.get("presetNameProp"), tags=tags, kv=kv, off=off,
             hash=hashlib.md5(repr(settings).encode()).hexdigest(),
             id=hashlib.md5(repr([x for x in settings if x[0] not in OUTPUT]).encode()).hexdigest()[:12], family=FAMILY.get(tree["type"]), amp=None, gain=None,
             pedals={}, effects=[], traits=set())
    F["amp_off"] = state["amp_off"] or any(num(kv.get(k)) == 0 for k in ("ampsActive", "activeAmps", "activeAmpSection"))
    if not F["family"]:
        return F
    P = PLUGINS[F["family"]]
    s = 0 if F["family"] == "nameless" else num(kv.get("selectedAmp", kv.get("ampType")))
    if s is not None and 0 <= int(s) < len(P["amps"]):
        F["amp"] = P["amps"][int(s)]
        F["gain"] = next((num(kv[k]) for k in P["gain_knobs"][F["amp"]] if num(kv.get(k)) is not None), None)
    pedals_off = any(num(kv.get(k)) == 0 for k in ("pedalsActive", "activePedalSection", "pedalSectionActive"))
    for name, d in P["drive_pedals"].items():
        if (num(kv.get(d["on"])) or 0) > .5 and d["on"] not in off and not pedals_off:
            F["pedals"][name] = num(kv.get(d["amount"])) or 0
    _effects(F, P)
    return F


def _effects(F, P):
    kv, off = F["kv"], F["off"]
    behind = {name: section for section, names in P["formats"][F["type"]].items() for name in names}
    for e in P["effects"]:
        if num(kv.get(behind.get(e["name"]))) == 0:
            continue
        # the X wah has no switch of its own, only its section's
        if not any(k in kv and k not in off and (k == "wahSensitivity" or (num(kv[k]) or 0) > .5) for k in e["on"]):
            continue
        mix = next((num(kv[k]) for k in e["mix"] if num(kv.get(k)) is not None), None)
        if mix is not None and mix <= .02:
            continue
        length = next(((num(kv[d["knob"]]), d["unit"]) for d in e["length"] if num(kv.get(d["knob"])) is not None), None)
        if length and length[1] == "ms":
            length = (length[0] / 1000, "s")
        F["effects"].append({"name": e["name"], "kind": e["kind"], "mix": mix, "length": length})
    kinds = {e["kind"] for e in F["effects"]}

    def v(k):
        return (num(kv.get(k)) or 0) if k not in off else 0

    F["traits"] = set(kinds)
    old_shimmer = F["type"] in ("neural_dsp_gojira", "neural_dsp_cory_wong", "neural_dsp_petrucci", "neural_dsp_timhenson")
    if "reverb" in kinds and max(v("reverbShimmer"), v("washShimmer"), v("reverbMode") if old_shimmer else 0) > .5:
        F["traits"].add("shimmer")
    if v("reverbFreezeActive") > .5:
        F["traits"].add("freeze")
    if "delay" in kinds and max(v("delayCrystals"), v("delayCrystal"), v("delayIcicles")) > .15:
        F["traits"].add("pitched delay")
    if "synth" in kinds and v("synthArpActive") > .5:
        F["traits"].add("arpeggiator")
    if v("doublerActive") > .5:
        F["traits"].add("doubler")


# ---------------------------------------------------------------- model
def inputs(F):
    """Model inputs. Every amp, pedal and switch gets its own weight per plugin, plus a few shared ones."""
    kv, fam, P = F["kv"], F["family"], PLUGINS[F["family"]]
    amp = fam + "/" + F["amp"]
    g = 0.5 if F["gain"] is None else max(0, min(1.2, F["gain"]))
    c = 2 * (g - .4)
    v = {"b": 1.0, "amp:" + amp: 1.0, "g": c, "g:" + amp: c, "g2": c * c, "hot": 5 * max(0, g - .6)}
    if F["amp"] in ("clean", "funk", "vibroverb", "acoustic"):
        v["cl"], v["clhot"] = 1.0, 5 * max(0, g - .6)
    dirt, boost = [], []
    for p, amount in F["pedals"].items():
        d = P["drive_pedals"][p]
        (boost if d["kind"] == "boost" else dirt).append(amount)
        v[f"on:{fam}.{p}"], v[f"amt:{fam}.{p}"] = 1.0, 2 * min(1.2, amount)
        if num(kv.get(d["level"])) is not None:
            v["lvl:" + d["kind"]] = 2 * (min(1.2, num(kv[d["level"]])) - .5)
        if (num(kv.get(d.get("overdrive_mode"))) or 0) > .5:
            v["overdrive_mode"] = 1.0
    if dirt:
        v["pon"], v["ped"], v["pg"] = 1.0, 2 * min(1.2, max(dirt)), 2 * max(dirt) * g
    if boost:
        v["bon"], v["bst"] = 1.0, 2 * min(1.2, max(boost))
    if len(dirt) > 1:
        v["p2"] = 1.0
    ig = num(kv.get("inputGain", kv.get("input_gain")))
    if ig is not None and abs(ig) <= 24:
        v["ig"] = ig / 12
    for k in P["switches"].get(F["amp"], []):
        if num(kv.get(k)):
            v[f"sw:{amp}.{k}"] = num(kv[k])
    if fam == "nameless":
        v["ng2"] = num(kv.get("ampGain2", kv.get("gain2"))) or 0
    master = next((num(kv[k]) for k in (F["amp"] + "Master", F["amp"] + "AmpMaster", "ampMvc") if num(kv.get(k)) is not None), None)
    if master is not None:
        v["mst"], v["mst*g"] = 2 * (master - .5), 2 * (master - .5) * c
    return v


def _sig(z):
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def _apply(w, v):
    return _sig(sum(w.get(k, 0) * u for k, u in v.items()))


def scores(F, model):
    """(chance it is dirtier than clean, chance it is beyond crunch), or None if this plugin is not mapped."""
    if not F["amp"]:
        return None
    v = inputs(F)
    return _apply(model["dirty"], v), _apply(model["high_gain"], v)


def level(s):
    """Clean, Crunch or Distortion from the two scores."""
    if s[0] < .5:
        return "Distortion" if s[0] + s[1] >= 1 else "Clean"
    return "Distortion" if s[1] >= .5 else "Crunch"


def fit(rows, l2=.15, steps=500, rate=.6):
    w, acc = collections.defaultdict(float), collections.defaultdict(lambda: 1e-6)
    for _ in range(steps):
        grad = collections.defaultdict(float)
        for v, y in rows:
            e = _sig(sum(w[k] * u for k, u in v.items())) - y
            for k, u in v.items():
                grad[k] += e * u
        for k in grad:
            d = grad[k] + (l2 * w[k] if k != "b" else 0)
            acc[k] += d * d
            w[k] -= rate * d / math.sqrt(acc[k])
    return dict(w)


# ---------------------------------------------------------------- names and tags
CLEAN = re.compile(r"\bcleans?\b|\bpristine\b", re.I)
CRUNCH = re.compile(r"crunch|edge ?of ?break|break(ing)? ?up|\bpushed|driven clean|dirty ?clean|clean dirty", re.I)
SOME_GAIN = re.compile(r"\b(low|mid)[ -]?gain", re.I)         # good enough to train on, too loose to overrule settings
DIRTY = re.compile(r"distort|metal|djent|chug|heavy|(high|hi)[ -]?gain|brutal|thrash|sludge|filth|deathcore", re.I)
FUZZ = re.compile(r"\bfuzz|overdriv", re.I)
VAGUE = re.compile(r"\bish\b|lead|solo|boost|latency|don.?t do clean|almost clean", re.I)
ACOUSTIC = re.compile(r"\bacoustic|\bnylon|\bpiezo|ambicoustic", re.I)
with open(os.path.join(HERE, "bands.json"), encoding="utf8") as _fh:
    BANDS = [(b, re.compile(rx, re.I)) for b, rx in json.load(_fh)]


def label(F, stem):
    """What the author says the preset is: ('Clean'|'Crunch'|'Distortion'|None, 'tag'|'name'|None)."""
    t = set(F["tags"])
    if "High-Gain" in t:
        return "Distortion", "tag"
    if t & {"Edge Of Breakup", "Crunch"}:
        return "Crunch", "tag"
    if "Clean" in t and not t & {"Overdriven", "Metal"}:
        return "Clean", "tag"
    s = stem + " " + (F["name"] or "")
    clean, crunch, dirty = bool(CLEAN.search(s)), bool(CRUNCH.search(s)), bool(DIRTY.search(s) or FUZZ.search(s))
    if crunch and not DIRTY.search(s):
        return "Crunch", "name"
    if dirty and not clean and not crunch:
        return "Distortion", "name"
    if clean and not dirty and not crunch and not VAGUE.search(s):
        return "Clean", "name"
    return None, None


def band_of(F, stem):
    for i, t in enumerate((stem, F["name"] or "")):
        for b, rx in BANDS:
            if b == "Gojira" and i:                         # internal names often mean the plugin, not the band
                continue
            if rx.search(re.sub(r"^zip_", "", t)):
                return b


EARS = _optional(CORRECTIONS)


def gain_level(F, stem, model):
    """(level, needs listening). Your ears first, then the author's word, then the settings."""
    if preset_id(F) in EARS:
        return EARS[preset_id(F)], False
    if F["amp_off"]:
        return None, False
    said, _ = label(F, stem)
    s = scores(F, model)
    if said or s is None:
        return said, False
    close = abs(s[0] - .5) < .1 or (s[0] > .5 and abs(s[1] - .5) < .1)
    return level(s), close


def categorize(F, stem, model, current=""):
    """Return (folder, scores, reason). `current` is the folder the preset is in now."""
    s = scores(F, model)
    b = band_of(F, stem)
    if b:
        return "Bands/" + b, s, "band name"
    if current.startswith("Bands/") or current == "Special FX":
        return current, s, "kept"
    if stem.startswith("Pitch Change - "):
        return "Special FX", s, "pitch utility"
    synth = next((e for e in F["effects"] if e["kind"] == "synth"), None)
    if synth and (synth["mix"] or 0) >= .5:
        return "Special FX", s, "synth"
    if preset_id(F) in EARS:
        return EARS[preset_id(F)], s, "corrected by ear"
    said, src = label(F, stem)
    if F["amp"] == "piezo" or (ACOUSTIC.search(stem) and (s is None or s[1] < .5)):
        return "Acoustic", s, "piezo amp or name"
    if src == "name" and said == "Clean" and s and s[1] >= .95:
        said = None                                         # "clean" in the name, everything on ten
    if said:
        return said, s, src
    if s is None:
        return (current if current in ("Clean", "Crunch", "Distortion", "Acoustic") else "Unsorted"), s, "plugin not mapped"
    if F["amp_off"]:
        kinds = {PLUGINS[F["family"]]["drive_pedals"][p]["kind"] for p, a in F["pedals"].items() if a >= .3}
        return ("Distortion" if kinds - {"boost"} else "Clean"), s, "amp switched off"
    return level(s), s, "settings"


def traits(F, model):
    """Effects in use, with 'ambient' judged against what is normal for this plugin."""
    t = set(F["traits"])
    y = model["ambient"].get(F["family"])
    for e in F["effects"]:
        if y and e["kind"] == "reverb" and e["length"] and (e["mix"] or 0) >= y["mix"] and e["length"][0] >= y[e["length"][1]]:
            t.add("ambient")
    if t & {"shimmer", "freeze"}:
        t.add("ambient")
    return sorted(t)


# ---------------------------------------------------------------- commands
def presets(root):
    for r, _, fs in os.walk(root):
        for f in sorted(fs):
            if f.lower().endswith(".xml"):
                p = os.path.join(r, f)
                try:
                    yield p, os.path.splitext(f)[0], os.path.relpath(r, root).replace(os.sep, "/"), features(p)
                except (ValueError, IndexError, struct.error) as e:
                    print("skipped", p, "-", e, file=sys.stderr)


def load_model():
    with open(MODEL, encoding="utf8") as fh:
        return json.load(fh)


def cmd_analyze(root):
    m = load_model()
    with open("analysis.csv", "w", newline="", encoding="utf8") as fh:
        out = csv.writer(fh)
        out.writerow(["file", "plugin", "amp", "gain", "drive_pedals", "effects", "traits", "tags", "dirty", "high_gain", "category", "reason"])
        for p, stem, cur, F in presets(root):
            cat, s, why = categorize(F, stem, m, cur)
            a, b = (round(s[0], 2), round(s[1], 2)) if s else (None, None)
            tr = traits(F, m)
            out.writerow([os.path.relpath(p, root), F["type"], F["amp"], F["gain"], ";".join(f"{k}={v:.2f}" for k, v in F["pedals"].items()),
                          ";".join(e["name"] for e in F["effects"]), ";".join(tr), ";".join(map(str, F["tags"])), a, b, cat, why])
            print(f"{cat:24} {why:16} {stem}  [{', '.join(tr)}]")
    print("wrote analysis.csv")


def _free(path):
    base, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(path):
        path, k = f"{base} ({k}){ext}", k + 1
    return path


def cmd_sort(root, apply):
    m, seen, moves = load_model(), {}, []
    for p, stem, cur, F in presets(root):
        if F["hash"] in seen:
            moves.append((p, None, "duplicate of " + seen[F["hash"]]))
            continue
        seen[F["hash"]] = stem
        cat, _, why = categorize(F, stem, m, cur)
        if cat.lower() != cur.lower():
            moves.append((p, cat, why))
    aside = os.path.abspath(root).rstrip("\\/") + "_duplicates"
    for p, cat, why in moves:
        print(f"{os.path.relpath(p, root)}  ->  {cat or 'duplicates'}  ({why})")
        if apply:
            d = os.path.join(root, *cat.split("/")) if cat else aside
            os.makedirs(d, exist_ok=True)
            shutil.move(p, _free(os.path.join(d, os.path.basename(p))))
    print(len(moves), "moved" if apply else "would move - add --apply to do it")


def _loudness(F, table):
    """loudness.json holds the level with the output knob at 0 dB; null means the preset came out silent."""
    k = F and preset_id(F)
    level_at_zero = table.get(k)
    out = next((num(F["kv"][o]) for o in OUTPUT if o in F["kv"]), None) if F else None
    return {"loudness_lufs": None if level_at_zero is None or out is None else round(level_at_zero + out, 1),
            "silent_without_cabinet_file": k in table and level_at_zero is None}


def cmd_index(root):
    m, rows, loud = load_model(), [], _optional(LOUDNESS)
    for r, dirs, fs in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "tools", "docs")]
        for f in fs:
            if not f.lower().endswith(".xml"):
                continue
            rel = os.path.relpath(os.path.join(r, f), root).replace(os.sep, "/")
            parts, stem = rel.split("/"), os.path.splitext(f)[0]
            k = 2 if parts[0] == "Other plugins" else 1
            try:
                F = features(os.path.join(r, f))
            except (ValueError, IndexError, struct.error):
                F = None
            s = F and scores(F, m)
            gain, listen = gain_level(F, stem, m) if F else (None, False)
            rows.append({"id": preset_id(F) if F else "", "path": rel, "product": "/".join(parts[:k]), "category": parts[k],
                         "band": parts[k + 1] if parts[k] == "Bands" else "", "preset_name": (F and F["name"]) or stem,
                         "plugin_format": F["type"] if F else "unreadable", "amp_channel": (F and F["amp"]) or "",
                         "amp_gain": round(F["gain"], 2) if F and F["gain"] is not None else None,
                         "gain_level": gain or "", "needs_listening": listen,
                         # plugins that only ever had one version have nothing to warn about
                         "needs": "x" if F and F["family"] and len(PLUGINS[F["family"]]["formats"]) > 1 and F["type"].lower().endswith("-x") else "any",
                         **_loudness(F, loud), "dirty_score": round(s[0], 2) if s else None,
                         "high_gain_score": round(s[1], 2) if s else None,
                         "drive_pedals": sorted(F["pedals"]) if F else [],
                         "effects": [e["name"] for e in F["effects"]] if F else [], "traits": traits(F, m) if F else []})
    rows.sort(key=lambda x: x["path"])
    with open(os.path.join(root, "presets_index.json"), "w", encoding="utf8", newline="\n") as fh:
        json.dump(rows, fh, indent=1, ensure_ascii=False)
    with open(os.path.join(root, "presets_index.csv"), "w", encoding="utf8", newline="") as fh:
        out = csv.DictWriter(fh, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows({k: ";".join(v) if isinstance(v, list) else v for k, v in x.items()} for x in rows)
    _browse(root, rows)
    _search_page(root, rows)
    print(len(rows), "presets indexed")


def _browse(root, rows):
    """docs/BROWSE_BY_EFFECT.md: the less common effects, and which presets really use them."""
    common = {"reverb", "delay", "chorus", "doubler", "distortion", "spring reverb"}
    by = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows:
        for t in set(r["traits"]) - common:
            by[t][r["product"]].append(r)
    lines = ["# Browse by effect", "", "Generated by `python tools/neuraldsp_presets.py index .`. An effect is listed only if it is on and its "
             "section is not bypassed. \"Ambient\" means more reverb than usual for that plugin.", ""]
    for t in sorted(by):
        lines += [f"## {t.capitalize()}", ""]
        for prod in sorted(by[t]):
            links = [f"[{r['path'].split('/')[-1][:-4]}](../{urllib.parse.quote(r['path'])})" for r in by[t][prod]]
            lines += [f"**{prod}:** " + ", ".join(x.replace("|", "\\|") for x in links), ""]
    os.makedirs(os.path.join(root, "docs"), exist_ok=True)
    with open(os.path.join(root, "docs", "BROWSE_BY_EFFECT.md"), "w", encoding="utf8", newline="\n") as fh:
        fh.write("\n".join(lines))


def _search_page(root, rows):
    data = [{"id": r["id"], "name": r["path"].split("/")[-1][:-4], "inside": r["preset_name"], "path": r["path"], "plugin": r["product"].replace("Other plugins/", ""),
             "band": r["band"], "gain": r["gain_level"], "fx": r["traits"], "needs": r["needs"], "listen": r["needs_listening"],
             "lufs": r["loudness_lufs"], "silent": r["silent_without_cabinet_file"], "heavy": None if r["dirty_score"] is None else round(r["dirty_score"] + r["high_gain_score"], 2)}
            for r in rows]
    with open(os.path.join(HERE, "search_page.html"), encoding="utf8") as fh:
        page = fh.read()
    # "<" is escaped so a preset name can never end the script block
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    with open(os.path.join(root, "index.html"), "w", encoding="utf8", newline="\n") as fh:
        fh.write(page.replace("/*DATA*/", text))


def cmd_correct(path):
    with open(path, encoding="utf8") as fh:
        new = json.load(fh)
    if not isinstance(new, dict) or not all(re.fullmatch(r"[0-9a-f]{12}", str(k)) and v in LEVELS for k, v in new.items()):
        sys.exit("that is not a corrections file saved by the search page")
    EARS.update(new)
    with open(CORRECTIONS, "w", encoding="utf8", newline="\n") as fh:
        json.dump(dict(sorted(EARS.items())), fh, indent=1)
    print(len(new), "corrections added,", len(EARS), "in total. Run sort --apply and index to use them.")


def cmd_train(roots):
    data, seen, reverbs = [], set(), collections.defaultdict(lambda: {"mix": [], "rel": [], "s": []})
    for root in roots:
        for _, stem, _, F in presets(root):
            if not F["amp"] or F["hash"] in seen:
                continue
            seen.add(F["hash"])
            for e in F["effects"]:
                if e["kind"] == "reverb" and e["length"]:
                    reverbs[F["family"]]["mix"].append(e["mix"])
                    reverbs[F["family"]][e["length"][1]].append(e["length"][0])
            said = EARS.get(preset_id(F)) or label(F, stem)[0]
            said = said or ("Crunch" if SOME_GAIN.search(stem) else None)
            if said:
                key = " ".join(re.sub(r"[^a-z]+", " ", stem.lower()).split()[:2])     # keep a pack in one fold
                data.append((int(hashlib.md5(key.encode()).hexdigest(), 16) % 10, inputs(F), said, F["family"]))
    if len(data) < 100:
        sys.exit(f"only {len(data)} labelled presets found, not enough to train on")

    def both(rows):
        return {"dirty": fit([(v, y != "Clean") for _, v, y, _ in rows]), "high_gain": fit([(v, y == "Distortion") for _, v, y, _ in rows])}

    got = collections.Counter()
    for k in range(10):
        m = both([d for d in data if d[0] != k])
        for f, v, y, fam in data:
            if f == k:
                got[fam, y, level((_apply(m["dirty"], v), _apply(m["high_gain"], v)))] += 1
    kinds = ("Clean", "Crunch", "Distortion")
    print(f"{len(data)} labelled presets, 10-fold cross-validation\n")
    print("| Plugin | Presets | Right level | Clean and high-gain mixed up | Crunch found | Crunch calls right |\n|---|---|---|---|---|---|")
    for fam in ["all"] + sorted({f for f, _, _ in got}):
        c = collections.Counter()
        for (f, y, p), k in got.items():
            if fam in ("all", f):
                c[y, p] += k
        total, real, called = sum(c.values()), sum(c["Crunch", p] for p in kinds), sum(c[y, "Crunch"] for y in kinds)
        hit = c["Crunch", "Crunch"]
        print(f"| {fam} | {total} | {100 * sum(c[k, k] for k in kinds) / total:.0f}% | {c['Clean', 'Distortion'] + c['Distortion', 'Clean']} "
              f"| {hit} of {real} | {hit} of {called} |")

    def q(v, p):
        return sorted(v)[int(p * (len(v) - 1))] if v else 0

    m = {k: {a: round(b, 4) for a, b in sorted(w.items())} for k, w in both(data).items()}
    m["ambient"] = {f: {"mix": round(q(r["mix"], .5), 3), "rel": round(q(r["rel"], .6), 3), "s": round(min(q(r["s"], .6), 4), 2)}
                    for f, r in sorted(reverbs.items())}
    with open(MODEL, "w", encoding="utf8", newline="\n") as fh:
        json.dump(m, fh, indent=1)
    print("\nwrote", MODEL)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf8", errors="replace")
    a = [x for x in sys.argv[1:] if x != "--apply"]
    if len(a) == 2 and a[0] == "analyze" and os.path.isdir(a[1]):
        cmd_analyze(a[1])
    elif len(a) == 2 and a[0] == "sort" and os.path.isdir(a[1]):
        cmd_sort(a[1], "--apply" in sys.argv)
    elif len(a) == 2 and a[0] == "index" and os.path.isdir(a[1]):
        cmd_index(a[1])
    elif len(a) == 2 and a[0] == "correct" and os.path.isfile(a[1]):
        cmd_correct(a[1])
    elif len(a) >= 2 and a[0] == "train" and all(map(os.path.isdir, a[1:])):
        cmd_train(a[1:])
    else:
        sys.exit(__doc__)

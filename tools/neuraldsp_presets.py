#!/usr/bin/env python3
"""Read, classify and sort Neural DSP presets. Python 3.9+, standard library only.

  python neuraldsp_presets.py analyze <folder>          print each preset's class, write analysis.csv
  python neuraldsp_presets.py sort <folder>             dry run
  python neuraldsp_presets.py sort <folder> --apply     move files, set duplicates aside
  python neuraldsp_presets.py index <repo folder>       rebuild presets_index.json and .csv
  python neuraldsp_presets.py train <folder> [...]      refit the model on your own library

How it decides is described in docs/HOW_IT_WORKS.md.
"""
import collections, csv, hashlib, json, math, os, re, shutil, struct, sys
import xml.etree.ElementTree as ET

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clean_distortion_model.json")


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
# root tag -> (plugin family, amp in each slot). Checked against which amp's knobs authors edited per slot.
SLOTS = {
    "asato-X": ("asato", ["clean", "crunch", "lead"]),
    "cory-x": ("cory", ["funk", "clean", "snob"]), "neural_dsp_cory_wong": ("cory", ["funk", "clean", "snob"]),
    "gojira-X": ("gojira", ["clean", "rhythm", "lead"]), "neural_dsp_gojira": ("gojira", ["clean", "rhythm", "lead"]),
    "henson-x": ("henson", ["acoustic", "rhythm", "lead"]), "neural_dsp_timhenson": ("henson", ["acoustic", "rhythm", "lead"]),
    "mayer": ("mayer", ["vibroverb", "dumble", "twoRock", "threeInOne"]),
    "misha-x": ("misha", ["clean", "rhythm", "lead"]),
    "neural_dsp_archetype_abasi": ("abasi", ["clean", "rhythm", "lead"]),
    "petrucci-x": ("petrucci", ["piezo", "clean", "rhythm", "lead"]), "neural_dsp_petrucci": ("petrucci", ["piezo", "clean", "rhythm", "lead"]),
    "nolly": ("nolly", ["clean", "crunch", "rhythm", "lead"]), "nolly-x": ("nolly", ["clean", "crunch", "rhythm", "lead"]),
    "plini": ("plini", ["clean", "crunch", "lead"]), "plini-X": ("plini", ["clean", "crunch", "lead"]),
    "rabea-x": ("rabea", ["clean", "crunch", "lead"]),
    "nameless-X": ("nameless", ["nameless"]), "neuraldsp_fortin_nameless": ("nameless", ["nameless"]),
    "neuraldsp_fortin_nameless_preset": ("nameless", ["nameless"]),
}
GAIN_KEY = {("cory", "funk"): "amp1TubeSat", ("cory", "clean"): "amp2Volume", ("cory", "snob"): "amp3Volume",
            ("henson", "acoustic"): "cleanAmpGain", ("gojira", "clean"): "cleanAmpVolume"}
PEDALS = [("drive", "Drive"), ("drive", "Gain"), ("drive", "Overdrive"), ("drive1", "Gain"), ("drive1", "Drive"), ("drive2", "Gain"),
          ("overdrive", "Drive"), ("overdrive", "Gain"), ("overdrive1", "Drive"), ("overdrive2", "Gain"), ("bigRig", "Drive"),
          ("tuber", "Drive"), ("od", "Dist"), ("drt", "Dist"), ("fuzz", "Fuzz"), ("centaur", "Gain"), ("katana", "Boost"),
          ("boost", "Gain"), ("dist", "Mix"), ("grind", "Boost"), ("hexDrive", "Drive"), ("pedal2", "Overdrive"),
          ("pedal3", "Distortion"), ("pedal4", "Drive"), ("pedal5", "Gain"), ("overDrivePedal", "Gain")]
BOOSTS = {"katana", "boost", "grind"}                       # clean boosts, not dirt
IDENTITY = {"name", "isFavorite", "presetNameProp", "presetPathProp", "presetUIDProp", "editorSize", "version", "presetVersionProp"}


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
        if num(p.get("sectionActive")) == 0:                # whole pedal/amp section bypassed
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
    F = dict(type=tree["type"], name=root.get("name") or root.get("presetNameProp"), tags=tags, kv=kv,
             format="old" if any(k["type"] == "PARAM" for k in tree["kids"]) else "new",
             hash=hashlib.md5(repr(settings).encode()).hexdigest(), family=None, slot=None, amp=None, gain=None, pedals=[])
    F["amp_off"] = state["amp_off"] or any(num(kv.get(k)) == 0 for k in ("ampsActive", "activeAmps", "activeAmpSection"))
    if tree["type"] not in SLOTS:
        return F
    fam, amps = SLOTS[tree["type"]]
    F["family"] = fam
    s = 0 if fam == "nameless" else num(kv.get("selectedAmp", kv.get("ampType")))
    if s is not None and 0 <= int(s) < len(amps):
        a = amps[int(s)]
        F["slot"], F["amp"] = int(s), a
        for k in (GAIN_KEY.get((fam, a)), a + "Gain", a + "AmpGain", a + "Volume", a + "AmpVolume", "ampGain1", "gain1"):
            if k and num(kv.get(k)) is not None:
                F["gain"] = num(kv[k])
                break
    bypass = any(num(kv.get(k)) == 0 for k in ("pedalsActive", "activePedalSection", "pedalSectionActive"))
    for p, q in PEDALS:
        a, v = num(kv.get(p + "Active")), num(kv.get(p + q))
        if a and v is not None and p + "Active" not in off and not bypass:
            F["pedals"].append((p, round(v, 2)))
    return F


# ---------------------------------------------------------------- model
def inputs(F):
    kv, amp = F["kv"], F["family"] + "/" + F["amp"]
    g = num(kv.get("funkTubeSat", kv.get("amp1TubeSat"))) if amp == "cory/funk" else F["gain"]
    g = 0.5 if g is None else max(0, min(1.2, g))
    v = {"b": 1.0, "amp:" + amp: 1.0, "g": 2 * (g - .4), "g:" + amp: 2 * (g - .4), "hot": 5 * max(0, g - .6)}
    if F["amp"] in ("clean", "funk", "vibroverb", "acoustic"):
        v["cl"], v["clhot"] = 1.0, 5 * max(0, g - .6)
    dirt = [u for q, u in F["pedals"] if q not in BOOSTS]
    boost = [u for q, u in F["pedals"] if q in BOOSTS]
    if dirt:
        v["pon"], v["ped"], v["pg"] = 1.0, 2 * min(1.2, max(dirt)), 2 * max(dirt) * g
    if boost:
        v["bon"], v["bst"] = 1.0, 2 * min(1.2, max(boost))
    if len(dirt) > 1:
        v["p2"] = 1.0
    ig = num(kv.get("inputGain", kv.get("input_gain")))
    if ig is not None and abs(ig) <= 24:
        v["ig"] = ig / 12
    if amp == "cory/snob" and any((num(kv.get(k)) or 0) > .5 for k in ("snobDrive", "amp3Drive")):
        v["snobDrive"] = 1.0
    if amp == "henson/rhythm":
        v["hch"] = num(kv.get("rhythmChannel", kv.get("rhythmAmpChannel"))) or 0
    if amp == "misha/clean":
        v["cb"] = num(kv.get("cleanBoost")) or 0
    if amp == "asato/crunch":
        v["acm"] = num(kv.get("crunchAmpMode")) or 0
    if F["family"] == "nameless":
        v["nm"] = num(kv.get("ampInputMode", kv.get("channel"))) or 0
        v["ng2"] = num(kv.get("ampGain2", kv.get("gain2"))) or 0
    return v


def _sig(z):
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


def distortion_score(F, weights):
    """0 = clean, 1 = distorted, None if this plugin's amps are not mapped."""
    if not F["amp"]:
        return None
    return _sig(sum(weights.get(k, 0) * u for k, u in inputs(F).items()))


def fit(rows, l2=.15, steps=700, rate=.6):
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
DIRTY = re.compile(r"distort|metal|djent|chug|heavy|(high|hi)[ -]?gain|brutal|crunch|thrash|sludge|filth|\bfuzz|overdriv", re.I)
VAGUE = re.compile(r"edge|breakup|driven clean|dirty|pushed|ish\b|lead|solo|boost|latency", re.I)
ACOUSTIC = re.compile(r"\bacoustic|\bnylon|\bpiezo|ambicoustic", re.I)
with open(os.path.join(os.path.dirname(MODEL), "bands.json"), encoding="utf8") as _fh:
    BANDS = [(b, re.compile(rx, re.I)) for b, rx in json.load(_fh)]


def label(F, stem):
    """What the author says the preset is: ('Clean'|'Distortion'|None, 'tag'|'name'|None)."""
    t = set(F["tags"])
    dirty = t & {"High-Gain", "Overdriven", "Crunch"}
    if "Clean" in t and not dirty and "Edge Of Breakup" not in t:
        return "Clean", "tag"
    if dirty and "Clean" not in t:
        return "Distortion", "tag"
    s = stem + " " + (F["name"] or "")
    c, d = bool(CLEAN.search(s)), bool(DIRTY.search(s))
    if c == d or (c and VAGUE.search(s)):
        return None, None
    return ("Clean" if c else "Distortion"), "name"


def band_of(F, stem):
    for i, t in enumerate((stem, F["name"] or "")):
        for b, rx in BANDS:
            if b == "Gojira" and i:                         # internal names often mean the plugin, not the band
                continue
            if rx.search(re.sub(r"^zip_", "", t)):
                return b


def categorize(F, stem, weights, current=""):
    """Return (folder, score, reason). `current` is the folder the preset is in now."""
    p = distortion_score(F, weights)
    b = band_of(F, stem)
    if b:
        return "Bands/" + b, p, "band name"
    if current.startswith("Bands/") or current == "Special FX":
        return current, p, "kept"
    if stem.startswith("Pitch Change - "):
        return "Special FX", p, "pitch utility"
    said, src = label(F, stem)
    if F["amp"] == "piezo" or (ACOUSTIC.search(stem) and (p is None or p < .9)):
        return "Acoustic", p, "piezo amp or name"
    if src == "tag":
        return said, p, "tag"
    if re.search(r"don.?t do clean|almost clean|latency", stem, re.I) or (said == "Clean" and p is not None and p >= .98):
        said = None
    if said:
        return said, p, "name"
    here = current if current in ("Clean", "Distortion", "Acoustic") else None
    if p is None:
        return here or "Unsorted", p, "plugin not mapped"
    if F["amp_off"]:
        dirt = any(q not in BOOSTS and v >= .3 for q, v in F["pedals"])
        return ("Distortion" if dirt else "Clean"), p, "amp switched off"
    guess = "Distortion" if p >= .5 else "Clean"
    if .4 < p < .6:
        return here or guess, p, "borderline"
    return guess, p, "settings"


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
    w = load_model()
    with open("analysis.csv", "w", newline="", encoding="utf8") as fh:
        out = csv.writer(fh)
        out.writerow(["file", "plugin", "amp", "gain", "pedals_on", "tags", "distortion_score", "category", "reason"])
        for p, stem, cur, F in presets(root):
            cat, s, why = categorize(F, stem, w, cur)
            s = None if s is None else round(s, 2)
            out.writerow([os.path.relpath(p, root), F["type"], F["amp"], F["gain"], ";".join(f"{a}={b}" for a, b in F["pedals"]),
                          ";".join(map(str, F["tags"])), s, cat, why])
            print(f"{cat:28} {'' if s is None else s!s:5} {why:18} {stem}")
    print("wrote analysis.csv")


def _free(path):
    base, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(path):
        path, k = f"{base} ({k}){ext}", k + 1
    return path


def cmd_sort(root, apply):
    w, seen, moves = load_model(), {}, []
    for p, stem, cur, F in presets(root):
        if F["hash"] in seen:
            moves.append((p, None, "duplicate of " + seen[F["hash"]]))
            continue
        seen[F["hash"]] = stem
        cat, _, why = categorize(F, stem, w, cur)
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


def cmd_index(root):
    w, rows = load_model(), []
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
            s = F and distortion_score(F, w)
            rows.append({"path": rel, "product": "/".join(parts[:k]), "category": parts[k],
                         "band": parts[k + 1] if parts[k] == "Bands" else "", "preset_name": (F and F["name"]) or stem,
                         "plugin_format": F["type"] if F else "unreadable", "amp_channel": (F and F["amp"]) or "",
                         "amp_gain": round(F["gain"], 2) if F and F["gain"] is not None else None,
                         "distortion_score": None if s is None else round(s, 2)})
    rows.sort(key=lambda x: x["path"])
    with open(os.path.join(root, "presets_index.json"), "w", encoding="utf8", newline="\n") as fh:
        json.dump(rows, fh, indent=1, ensure_ascii=False)
    with open(os.path.join(root, "presets_index.csv"), "w", encoding="utf8", newline="") as fh:
        out = csv.DictWriter(fh, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)
    print(len(rows), "presets indexed")


def cmd_train(roots):
    data, seen = [], set()
    for root in roots:
        for _, stem, _, F in presets(root):
            said, _ = label(F, stem)
            if F["amp"] and said and F["hash"] not in seen:
                seen.add(F["hash"])
                key = " ".join(re.sub(r"[^a-z]+", " ", stem.lower()).split()[:2])     # keep a pack in one fold
                data.append((int(hashlib.md5(key.encode()).hexdigest(), 16) % 10, inputs(F), said == "Distortion"))
    if len(data) < 50:
        sys.exit(f"only {len(data)} labelled presets found, not enough to train on")
    right = 0
    for k in range(10):
        w = fit([(v, y) for f, v, y in data if f != k])
        right += sum((_sig(sum(w.get(a, 0) * b for a, b in v.items())) >= .5) == y for f, v, y in data if f == k)
    print(f"{len(data)} labelled presets, held-out accuracy {100 * right / len(data):.1f}%")
    with open(MODEL, "w", encoding="utf8") as fh:
        json.dump({k: round(x, 4) for k, x in sorted(fit([(v, y) for _, v, y in data]).items())}, fh, indent=1)
    print("wrote", MODEL)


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
    elif len(a) >= 2 and a[0] == "train" and all(map(os.path.isdir, a[1:])):
        cmd_train(a[1:])
    else:
        sys.exit(__doc__)

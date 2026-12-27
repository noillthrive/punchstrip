"""Does what a refusal of a manifest says: every edit it offers, made in the whole manifest and nothing else changed."""
import json
import re

LEFT = "이렇게 고친 뒤에도 남는 문제가 있습니다"          # the text itself says that more has to be changed


def without(m, names):
    """The manifest without the entries `names` ("grid.tempo_fold", "lead.octave", "reviewed")."""
    out = json.loads(json.dumps(m))
    for name in names:
        section, _, key = name.partition(".")
        (out.get(section, {}) if key else out).pop(key or section, None)
    return out


def with_grid(m, **entries):
    g = {**(m.get("grid") or {}), **entries}
    return {**m, "grid": {k: v for k, v in g.items() if v not in ([], None)}}


def _put(items, i, item):
    return [*items[:i], *([item] if item else []), *items[i + 1:]]


def offers(text, m):
    """[(the manifest after the edit, whether the text says that it is not enough yet)]"""
    out, g = [], m.get("grid") or {}
    folds, changes = g.get("tempo_fold") or [], g.get("meter_changes") or []
    parts = re.split(r"(?<=[다요]\.) ", text.replace("\n", " "))
    follow, enough = None, True
    for n, s in enumerate(parts):
        here, names = [], re.findall(r"((?:[a-z][\w.]+, )*[a-z][\w.]+) 항목을 빼[고면]", s)
        rest = without(m, names[0].split(", ")) if names else m
        if re.search(r"항목을 빼면", s):
            here.append(rest)
        for x in re.findall(r"grid\.tempo_bpm[을만도] 4분음표 기준 ([\d, 또는]+) BPM으로", s):
            here += [with_grid(rest, tempo_bpm=int(v)) for v in re.findall(r"\d+", x)]
        for x in re.findall(r"grid\.meter[를만도] ([\d/, 또는]+) 박자로", s):
            here += [with_grid(rest, meter=v) for v in re.findall(r"\d+/\d+", x)]
        for x in re.findall(r"예: (\{.*\})\)", s):
            here += [with_grid(m, **json.loads(x)["grid"]), json.loads(x)]        # added to the manifest, and as it stands
        said = " ".join(parts[:n + 1])
        if "이 값을 고치거나 빼 주세요" in s:
            here.append(without(m, [re.findall(r"(grid\.\w+): ", said)[-1]]))
        if "factor를 고치거나 이 항목을 빼 주세요" in s:
            here.append(without(m, ["grid.tempo_fold"]))
        elif line := re.findall(r"grid\.tempo_fold\[(\d+)\]\(마디", said):         # the lines of a list are done together
            i, use = int(line[-1]), re.search(r'"bars": (\[\d+, \d+\])처럼 적으면', s)
            if use or "이 항목을 빼 주세요" in s:
                follow = follow or dict(enumerate(folds))
                if use:
                    follow[i] = dict(follow[i], bars=json.loads(use[1]))
                else:
                    del follow[i]
        enough = enough and not (follow is not None and LEFT in s)
        if at := re.search(r"grid\.meter_changes: 마디 (\d+)부터", said):
            i = next(i for i, c in enumerate(changes) if c["bar"] == int(at[1]))
            for x in re.findall(r'줄여 주세요\("bars": (\d+)\)', s):
                here.append(with_grid(m, meter_changes=_put(changes, i, dict(changes[i], bars=int(x)))))
            for x in re.findall(r'옮겨 주세요\("bar": (\d+)\)', s):
                here.append(with_grid(m, meter_changes=_put(changes, i, dict(changes[i], bar=int(x)))))
            for x in re.findall(r"딱 떨어지는 박자(?:를 주세요)?\(예: ([\d/, ]+)\)", s):
                here += [with_grid(m, meter_changes=_put(changes, i, dict(changes[i], ts=v))) for v in x.split(", ")]
        for x in re.findall(r'한 마디 늘려 주세요\("bars": (\[\d+, \d+\])\)', s):
            j = next(j for j, f in enumerate(folds) if (f.get("bars") or [0])[0] == json.loads(x)[0])
            here.append(with_grid(m, tempo_fold=_put(folds, j, dict(folds[j], bars=json.loads(x)))))
        for j, x in re.findall(r'grid\.tempo_fold\[(\d+)\]의 범위를 "bars": (\[\d+, \d+\])처럼', s):
            here.append(with_grid(m, tempo_fold=_put(folds, int(j), dict(folds[int(j)], bars=json.loads(x)))))
        for i in re.findall(r"grid\.meter_changes\[(\d+)\] 항목을 빼 주세요", s):
            here.append(with_grid(m, meter_changes=_put(changes, int(i), None)))
        if '"auto_rephase": false처럼' in s:
            here.append(with_grid(m, auto_rephase=False))
        out += [(x, n + 1 < len(parts) and LEFT in parts[n + 1]) for x in here]
    if follow is not None:
        out.append((with_grid(m, tempo_fold=[follow[i] for i in sorted(follow)]), not enough))
    return out

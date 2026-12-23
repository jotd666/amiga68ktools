"""renders the VGM rips (YM2151 + OKI6295 logs) to .wav files with VGMPlay,
for the CD32 audio tracks (44100 Hz, 16 bit, stereo)

VGMPlay does the emulation: this script writes a VGMPlay.ini with the
options (wave logging only, no playback: fast) in a temporary directory,
runs VGMPlay there on each file and renames the result. Works with the
legacy VGMPlay (0.40.x, no -c option) and the newer ones.

usage: vgm2wav.py INPUT... [options]
  INPUT                VGM files, directories (all their .vgm/.vgz files) or
                       wildcard patterns, expanded by the script (cmd doesn't):
                       "vgm/*Race*.vgz"
  -o, --output DIR     output directory (default: wav, next to the first
                       input)
  -l, --loops N        number of loops of the looping tunes (default: 2)
  -f, --fade SECONDS   fade out after the last loop (default: 5, 0: no fade,
                       the tune stops at the end of the last loop)
  -n, --naming MODE    source: same name as the VGM file (default)
                       cd: trackNN.wav, the CD32 track numbers (2 + position
                           of the tune command in music_codes, amiga.68k;
                           track 1 is the data track)
                       command: music_XX.wav, XX: JSA command of the tune
  --volume V           VGMPlay volume (default: 1.0)
  --rate HZ            sample rate (default: 44100, CD audio)
  --vgmplay PATH       VGMPlay executable (default: vgmplay/VGMPlay in PATH)

cd and command naming use the command -> VGM track table of copy_music.py
(MUSIC) and render only the tunes the game plays
"""
import argparse, glob, os, re, shutil, subprocess, sys, tempfile, pathlib, wave

this_dir = pathlib.Path(__file__).absolute().parent
amiga_src = this_dir / ".." / ".." / "src" / "amiga" / "amiga.68k"

def music_table():
    """JSA command -> VGM track number ("01".."20")"""
    sys.path.insert(0, str(this_dir))
    import copy_music
    return copy_music.MUSIC

def cd_order():
    """JSA commands in music_codes order (amiga.68k): CD track = 2 + index"""
    text = amiga_src.read_text(errors="replace")
    m = re.search(r"^music_codes:\s*\n((?:\s*\.byte\s+[^\n]*\n)+)", text, re.M)
    if not m:
        raise SystemExit("music_codes not found in %s" % amiga_src)
    codes = []
    for line in m.group(1).splitlines():
        line = line.split("|")[0]
        for v in line.replace(".byte", "").split(","):
            v = v.strip()
            if v:
                n = int(v, 0)
                if n < 0:
                    return codes
                codes.append(n)
    return codes

def find_vgmplay(path):
    if path:
        return path
    for name in ("vgmplay", "VGMPlay"):
        p = shutil.which(name)
        if p:
            return p
    raise SystemExit("VGMPlay not found in PATH (use --vgmplay)")

def collect_inputs(inputs):
    """files, directories and wildcard patterns -> sorted VGM paths"""
    files = []
    for i in inputs:
        if os.path.isdir(i):
            found = [os.path.join(i, f) for f in os.listdir(i)]
        elif os.path.isfile(i):
            found = [i]			# (names with [ ] aren't patterns)
        elif glob.has_magic(i):
            found = glob.glob(i)
        else:
            found = [i]
        for f in found:
            if not os.path.isfile(f):
                raise SystemExit("no such file: %s" % f)
            if f.lower().endswith((".vgm", ".vgz")) and f not in files:
                files.append(f)
    return sorted(files, key=lambda f: os.path.basename(f))

def render(vgmplay, src, dst, loops, fade, volume, rate):
    """renders one VGM file to dst (.wav)"""
    ini = ("[General]\n"
           "SampleRate = %d\n"
           "LogSound = 1\n"            # wave logging only, no playback
           "MaxLoops = %d\n"
           "FadeTime = %d\n"           # ms, after the last loop
           "JinglePause = 0\n"         # no silence after non-looping tunes
           "FadeRAWLogs = False\n"
           "Volume = %s\n") % (rate, loops, int(fade * 1000), volume)
    with tempfile.TemporaryDirectory() as tmp:
        # VGMPlay reads VGMPlay.ini (vgmplay.ini on Linux) from the directory
        # of the files it plays
        for name in ("VGMPlay.ini", "vgmplay.ini"):
            with open(os.path.join(tmp, name), "w") as f:
                f.write(ini)
        ext = os.path.splitext(src)[1].lower()
        tmp_in = os.path.join(tmp, "in" + ext)
        shutil.copy(src, tmp_in)
        subprocess.run([vgmplay, "in" + ext], cwd=tmp, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
        out = os.path.join(tmp, "in.wav")
        if not os.path.exists(out) or os.path.getsize(out) <= 44:
            raise RuntimeError("VGMPlay produced no wave for %s" % src)
        shutil.move(out, dst)
    with wave.open(dst) as w:
        return w.getnframes() / w.getframerate()

def main():
    ap = argparse.ArgumentParser(description="VGM rips -> .wav (VGMPlay)")
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("-o", "--output")
    ap.add_argument("-l", "--loops", type=int, default=2)
    ap.add_argument("-f", "--fade", type=float, default=5.0)
    ap.add_argument("-n", "--naming", choices=("source", "cd", "command"), default="source")
    ap.add_argument("--volume", type=float, default=1.0)
    ap.add_argument("--rate", type=int, default=44100)
    ap.add_argument("--vgmplay")
    args = ap.parse_args()

    if args.loops < 1:
        raise SystemExit("--loops: at least 1")
    vgmplay = find_vgmplay(args.vgmplay)
    vgms = collect_inputs(args.inputs)
    if not vgms:
        raise SystemExit("no .vgm/.vgz file in %s" % " ".join(args.inputs))
    first = args.inputs[0]
    out_dir = args.output or os.path.join(first if os.path.isdir(first) else os.path.dirname(vgms[0]), "wav")
    os.makedirs(out_dir, exist_ok=True)

    jobs = []  # (source file, output name)
    if args.naming == "source":
        jobs = [(f, os.path.splitext(os.path.basename(f))[0] + ".wav") for f in vgms]
    else:
        table = music_table()
        codes = cd_order() if args.naming == "cd" else sorted(table)
        for i, code in enumerate(codes):
            track = table.get(code)
            files = [f for f in vgms if track and os.path.basename(f).startswith(track + " ")]
            name = "track%02d.wav" % (i + 2) if args.naming == "cd" else "music_%02x.wav" % code
            if not files:
                if len(args.inputs) == 1 and os.path.isdir(first):
                    print("missing: command %02x (VGM track %s) -> %s" % (code, track, name))
                continue
            jobs.append((files[0], name))

    for src, name in jobs:
        dst = os.path.join(out_dir, name)
        secs = render(vgmplay, src, dst, args.loops, args.fade, args.volume, args.rate)
        print("%s -> %s (%d:%04.1f)" % (os.path.basename(src), name, secs // 60, secs % 60))

if __name__ == "__main__":
    main()

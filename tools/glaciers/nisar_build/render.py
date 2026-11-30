"""Colours, stills and a preview video for a NISAR layer (NISAR timelapse, steps 5-6).

    render.py NAME A164 sheet [--months 2026-01 2026-08]   palettes side by side, whole area + two crops
    render.py NAME A164 video --palette hh_hv [--scale 4]    every month, dated, OUT/NAME/preview_<layer>.mp4

Fixed ranges (not per image), so one colour means the same thing in every month.
The S1 builds' 3x3 Lee filter (build.lee) is applied to each band first.
Palettes:
  hh_hv  R = HH [-22, 2], G = HV [-28, -5], B = HH-HV [1, 14]: the S1 scheme with VV->HH,
         VH->HV, ranges from the data (land medians HH -8.5, HV -16, HH-HV 6.6 in
         January and August 2026; the S1 ranges saturated L-band land to yellow)
  hh     HH [-22, 2] grey
  hv     HV [-28, -5] grey
"""
import argparse, glob, os, subprocess, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 's1_build'))
OUT = '/Volumes/Nunatak/glacier_nisar'
FFMPEG = '/opt/homebrew/bin/ffmpeg'
CROPS = {'Icy Bay heads (Yahtse, Guyot, Tyndall)': (0.11, 0.0, 0.38, 0.49),   # fractions of the grid: x0, y0, x1, y1
         'Sitkagi lagoons': (0.62, 0.45, 0.86, 0.75)}


def lee(img):
    import build
    return build.lee(img)


def scale(a, lo, hi):
    return (np.clip((np.nan_to_num(a, nan=lo) - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)


def paint(hh, hv, pal):
    if pal == 'hh_hv':
        return np.dstack([scale(hh, -22, 2), scale(hv, -28, -5), scale(hh - hv, 1, 14)])
    if pal == 'hh':
        g = scale(hh, -22, 2); return np.dstack([g, g, g])
    if pal == 'hv':
        g = scale(hv, -28, -5); return np.dstack([g, g, g])
    raise SystemExit('unknown palette ' + pal)


def load(d, m, step):
    z = np.load(os.path.join(d, m + '.npz'))
    hh = z['hh'][::step, ::step].astype(np.float32); hv = z['hv'][::step, ::step].astype(np.float32)
    return lee(hh), lee(hv)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name'); ap.add_argument('layer'); ap.add_argument('what', choices=['sheet', 'video'])
    ap.add_argument('--months', nargs='*'); ap.add_argument('--palette', default='hh_hv')
    ap.add_argument('--scale', type=int, default=4)
    a = ap.parse_args()
    od = os.path.join(OUT, a.name); d = os.path.join(od, a.layer)
    months = sorted(os.path.basename(f)[:7] for f in glob.glob(os.path.join(d, '*.npz')) if '.part' not in f)
    try:
        font = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial Bold.ttf', 40)
        small = ImageFont.truetype('/System/Library/Fonts/Supplemental/Arial Bold.ttf', 22)
    except OSError:
        font = small = ImageFont.load_default()
    if a.what == 'sheet':
        ms = a.months or [months[0], months[len(months) // 2]]
        pals = ['hh_hv', 'hh', 'hv']
        rows = []
        for m in ms:
            whole = load(d, m, 8)
            full = load(d, m, 1)
            H, W = full[0].shape
            for pal in pals:
                tiles = [Image.fromarray(paint(*whole, pal)).resize((960, 600))]
                for cname, (x0, y0, x1, y1) in CROPS.items():
                    sl = (slice(int(y0 * H), int(y1 * H)), slice(int(x0 * W), int(x1 * W)))
                    tiles.append(Image.fromarray(paint(full[0][sl], full[1][sl], pal)).resize((960, 600), Image.LANCZOS))
                row = Image.new('RGB', (960 * 3 + 20, 640), 'white')
                for k, t in enumerate(tiles):
                    row.paste(t, (k * 970, 40))
                ImageDraw.Draw(row).text((8, 6), f'{m}   palette {pal}   |   whole area  |  ' + '  |  '.join(CROPS), fill='black', font=small)
                rows.append(row)
        sheet = Image.new('RGB', (rows[0].width, 640 * len(rows)), 'white')
        for k, r in enumerate(rows):
            sheet.paste(r, (0, k * 640))
        fp = os.path.join(od, f'sheet_{a.layer}.jpg'); sheet.save(fp, quality=88); print(fp)
        return
    fd = os.path.join(od, f'preview_{a.layer}'); os.makedirs(fd, exist_ok=True)
    for k, m in enumerate(months):
        im = Image.fromarray(paint(*load(d, m, a.scale), a.palette))
        z = np.load(os.path.join(d, m + '.npz'))
        ImageDraw.Draw(im).text((24, 16), f"{m}   NISAR L-band, ascending track {a.layer[1:]}   ({str(z['start'])[:10]}, {z['release']})",
                                font=font, fill='white', stroke_width=3, stroke_fill='black')
        im.save(os.path.join(fd, f'{k:04d}.png'))
    fp = os.path.join(od, f'preview_{a.layer}.mp4')
    subprocess.run([FFMPEG, '-y', '-loglevel', 'error', '-framerate', '1.5', '-i', os.path.join(fd, '%04d.png'),
                    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '20', '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2',
                    '-movflags', '+faststart', fp], check=True)
    print(fp, len(months), 'months')


if __name__ == '__main__':
    main()

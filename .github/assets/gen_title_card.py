#!/usr/bin/env python3

from PIL import Image, ImageDraw, ImageFont
import sys

W, H = 1920, 640
BG = (13, 17, 23)

img = Image.new('RGB', (W, H), BG)
d = ImageDraw.Draw(img)


def load_font(sz):
    for p in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/ubuntu/UbuntuMono-R.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ]:
        try:
            return ImageFont.truetype(p, sz)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


F_LABEL = load_font(38)
F_CELL  = load_font(22)
F_NODE  = load_font(28)

GREEN = (63, 185, 80)
RED   = (248, 81, 73)
FG    = (200, 210, 220)
DIM   = (110, 120, 130)
USED  = (8, 31, 100)
FREE  = (15, 56, 180)

LW     = 3
TIP    = 14
TIP_W  = 8
PAD    = 18

LABEL_H   = 46
LABEL_GAP = 10
BLOCK_SEP = 70

COLS = 16
ROWS = 4
CELL = 42

bitmap_w = COLS * CELL
bitmap_h = ROWS * CELL

bitmap_data = [
    [1,1,1,0,0,1,1,1,1,0,1,1,0,0,0,1],
    [1,0,1,1,1,1,0,0,1,1,1,1,1,0,1,1],
    [0,0,1,1,1,0,1,1,1,1,0,0,1,1,1,1],
    [1,1,0,0,0,1,1,1,0,1,1,1,1,0,0,1],
]


def centered_text(y, text, font, color):
    tw = d.textlength(text, font=font)
    d.text(((W - tw) / 2, y), text, fill=color, font=font)


def arrowhead_right(x, y, color):
    d.polygon([(x, y), (x - TIP, y - TIP_W), (x - TIP, y + TIP_W)],
              fill=color)


NODE_COUNT = 5
NODE_W   = 160
NODE_H   = 60
NODE_GAP = 80
nodes_w = NODE_COUNT * NODE_W + (NODE_COUNT - 1) * NODE_GAP
nodes_total_h = LABEL_H + LABEL_GAP + NODE_H

bitmap_total_h = LABEL_H + LABEL_GAP + bitmap_h
total_h = bitmap_total_h + BLOCK_SEP + nodes_total_h
y0 = (H - total_h) / 2

bitmap_label_y = y0
bitmap_grid_y = y0 + LABEL_H + LABEL_GAP
bitmap_x0 = (W - bitmap_w) / 2

centered_text(bitmap_label_y, "Block Bitmap", F_LABEL, GREEN)

for row in range(ROWS):
    for col in range(COLS):
        x = bitmap_x0 + col * CELL
        y = bitmap_grid_y + row * CELL
        bit = bitmap_data[row][col]
        color = USED if bit else FREE
        d.rectangle([x, y, x + CELL - 1, y + CELL - 1], fill=color)
        label = str(bit)
        tw = d.textlength(label, font=F_CELL)
        bbox = d.textbbox((0, 0), label, font=F_CELL)
        th = bbox[3] - bbox[1]
        d.text((x + (CELL - tw) / 2, y + (CELL - th) / 2 - bbox[1]),
               label, fill=FG, font=F_CELL)

for i in range(ROWS + 1):
    y = bitmap_grid_y + i * CELL
    d.line([(bitmap_x0, y), (bitmap_x0 + bitmap_w, y)],
           fill=GREEN, width=LW)
for i in range(COLS + 1):
    x = bitmap_x0 + i * CELL
    d.line([(x, bitmap_grid_y), (x, bitmap_grid_y + bitmap_h)],
           fill=GREEN, width=LW)

nodes_label_y = y0 + bitmap_total_h + BLOCK_SEP
nodes_y = nodes_label_y + LABEL_H + LABEL_GAP
nodes_x0 = (W - nodes_w) / 2

centered_text(nodes_label_y, "struct ext4_free_block_range", F_LABEL, RED)

extents = [
    (3, 2), (9, 1), (12, 3), (17, 1), (22, 2)
]

for i, (start, length) in enumerate(extents):
    x = nodes_x0 + i * (NODE_W + NODE_GAP)
    y = nodes_y

    d.rectangle([x, y, x + NODE_W, y + NODE_H], fill=FREE, outline=RED,
                width=LW)

    label = f"{{{start},{length}}}"
    tw = d.textlength(label, font=F_NODE)
    bbox = d.textbbox((0, 0), label, font=F_NODE)
    th = bbox[3] - bbox[1]
    lx = x + (NODE_W - tw) / 2
    ly = y + (NODE_H - th) / 2 - bbox[1]
    d.text((lx, ly), label, fill=FG, font=F_NODE)

    if i < NODE_COUNT - 1:
        ax1 = x + NODE_W + PAD
        ax2 = x + NODE_W + NODE_GAP - PAD
        ay = y + NODE_H / 2
        d.line([(ax1, ay), (ax2 - TIP, ay)], fill=RED, width=LW)
        arrowhead_right(ax2, ay, RED)

last_x = nodes_x0 + (NODE_COUNT - 1) * (NODE_W + NODE_GAP) + NODE_W
mid_y = nodes_y + NODE_H / 2
stub_end = last_x + PAD + 44
d.line([(last_x + PAD, mid_y), (stub_end - TIP, mid_y)], fill=RED, width=LW)
arrowhead_right(stub_end, mid_y, RED)
d.text((stub_end + 10, mid_y - 14), "...", fill=RED, font=F_NODE)

out = sys.argv[1] if len(sys.argv) > 1 else "title_card.png"
img.save(out, "PNG")
print(f"Saved {W}x{H} to {out}")

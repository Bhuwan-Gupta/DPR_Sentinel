"""Drawing inspection in unrotated crop coordinates. Only the caller maps to display space."""
from dataclasses import dataclass
import re

import cv2
import numpy as np
import pymupdf as fitz


STATION = re.compile(r"\b(?:\d{1,4}\s*\+\s*\d{3}|(?:ch\.?|km)\s*[:=]?\s*\d+(?:\.\d+)?)\b", re.I)


def category(text):
    if re.search(r"\blegends?\b", text, re.I):
        return "legend"
    if re.search(r"\b(?:schedule|tabulation)\b", text, re.I):
        return "schedule"
    if STATION.search(text):
        return "station"
    if re.search(r"\d|[Øø]", text):
        return "callout"
    return "annotation"


@dataclass
class Crop:
    box: fitz.Rect
    category: str


def legend_labels(page, lines):
    """Find aligned label rows with adjacent colored line samples."""
    scale = min(3, 1800 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, annots=False)
    rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
    colored = (np.ptp(rgb, axis=2) > 55).astype(np.uint8)
    strokes = cv2.morphologyEx(colored, cv2.MORPH_OPEN, np.ones((1, 10), np.uint8))
    rows = []
    for text, box in lines:
        if not text.isupper() or len(text)<4:
            continue
        x, y = int(box.x0 * scale), int(box.y0 * scale)
        height = max(1, int(box.height * scale))
        strip = strokes[max(y, 0):y+height+1, max(0,x-9*height):max(0,x-2)]
        if strip.size and strip.sum(axis=1).max() >= 2*height:
            rows.append((text, box))
    return {tuple(box) for _, box in rows if sum(
        abs(other.x0-box.x0)<box.height and abs(other.y0-box.y0)<8*box.height
        for _, other in rows) >= 3}


def closed_cells(page, clip):
    scale = min(3, 1600 / max(clip.width, clip.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, colorspace=fitz.csGRAY, annots=False)
    gray = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    ink = cv2.threshold(gray, 190, 255, cv2.THRESH_BINARY_INV)[1]
    horizontal = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, 15), np.uint8))
    vertical = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((12, 1), np.uint8))
    contours, tree = cv2.findContours(horizontal | vertical, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    for index, contour in enumerate(contours):
        x, y, w, h = cv2.boundingRect(contour)
        if tree[0,index,3] >= 0 and w >= 10 and h >= 8 and cv2.contourArea(contour) >= .85*w*h:
            yield fitz.Rect(pix.x+x, pix.y+y, pix.x+x+w, pix.y+y+h) / scale


def propose(page, lines, images, paths, legend):
    """Locate ruled grids and text-like ink at preview resolution before high-DPI OCR."""
    bounds = page.rect
    scale = min(2.0, 1600 / max(bounds.width, bounds.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, annots=False)
    gray = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
    ink = cv2.threshold(gray, 175, 255, cv2.THRESH_BINARY_INV)[1]
    def rect(component):
        x, y, w, h = cv2.boundingRect(component)
        return fitz.Rect(x/scale, y/scale, (x+w)/scale, (y+h)/scale) & bounds
    horizontal = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, 30), np.uint8))
    vertical = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((18, 1), np.uint8))
    cross = horizontal & vertical
    # Group neighboring intersections instead of following a border around the entire sheet.
    intersections = cv2.dilate(cross, np.ones((17, 37), np.uint8))
    tables = []
    # Adjacent rectangular cells form a stronger grid proposal than intersecting
    # alignment strokes. This also catches widely spaced schedule columns.
    grid = horizontal | vertical
    cells = np.zeros_like(grid)
    for c in cv2.findContours(grid, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x,y,w,h = cv2.boundingRect(c)
        if 7 <= w <= pix.width*.7 and 3 <= h <= pix.height*.12 and cv2.contourArea(c) >= .75*w*h:
            cv2.rectangle(cells,(x-1,y-1),(x+w,y+h),255,-1)
    for c in cv2.findContours(cells,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]:
        x,y,w,h=cv2.boundingRect(c)
        if cv2.connectedComponents(cross[y:y+h,x:x+w])[0]>=7:
            tables.append((rect(c)+(-2,-2,2,2)) & bounds)
    for contour in cv2.findContours(intersections, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        box = rect(contour)
        x,y,w,h = cv2.boundingRect(contour)
        if w >= 55 and h >= 27 and cv2.connectedComponents(cross[y:y+h,x:x+w])[0] >= 7:
            tables.append(box)
    # Vector grid paths supply exact full-table extents when strokes are farther apart.
    ruled = [p for p in paths if 1 <= len(p['items']) <= 8 and all(
        i[0]=='re' or (i[0]=='l' and (abs(i[1].x-i[2].x)<0.5 or abs(i[1].y-i[2].y)<0.5))
        for i in p['items'])]
    if 4 <= len(ruled) <= 400:
        for box in page.cluster_drawings(drawings=ruled):
            if box.width>20 and box.height>10 and box.get_area()<0.96*bounds.get_area():
                tables.append((box+(-2,-2,2,2)) & bounds)
    # Limit expensive discovery on CAD grids and report incomplete coverage.
    tables.sort(key=lambda b:b.get_area(), reverse=True)
    distinct = []
    for box in tables:
        if not any((box & b).get_area() >= .85*box.get_area() for b in distinct):
            distinct.append(box)
    raster = [fitz.Rect(i['bbox']) & bounds for i in images]
    raster = [b for b in raster if not b.is_empty]
    if not raster and lines:
        return distinct[:4], [], len(distinct)>4
    mask=np.zeros_like(ink)
    for b in raster or [bounds]:
        cv2.rectangle(mask,(int(b.x0*scale),int(b.y0*scale)),(int(b.x1*scale),int(b.y1*scale)),255,-1)
    glyphs = (ink & mask) & ~(horizontal | vertical)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(glyphs)
    keep = np.zeros(count, np.uint8)
    for k, (x,y,w,h,area) in enumerate(stats[1:],1):
        if 2<=h<=45 and 1<=w<=90 and 3<=area<=800:
            keep[k]=255
    grouped=cv2.dilate(keep[labels],np.ones((3,13),np.uint8))
    crops=[]
    clipped_legend = False
    legend_crops = set()
    for contour in cv2.findContours(grouped,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]:
        b=(rect(contour)+(-2,-2,2,2)) & bounds
        if b.width<8 or b.height<3: continue
        nearby=[(text,box) for text,box in lines if box.intersects(b)]
        label=next((category(t) for t,_ in nearby if category(t) in ('legend','station','schedule')), 'annotation')
        if any(b in table for table in distinct): label='schedule'
        # Aerial ink can connect a native legend to a distant structure table.
        # Keep each swatch label in its own crop instead of assigning the entire
        # connected component to the legend or joining words across the gutter.
        legend_rows = [box for _, box in nearby if tuple(box) in legend]
        if legend_rows:
            for row in legend_rows:
                clip = (row + (-2, -1, 2, 1)) & bounds
                if tuple(clip) not in legend_crops:
                    crops.append(Crop(clip, "legend"))
                    legend_crops.add(tuple(clip))
            clipped_legend |= not any(b in (row + (-2, -1, 2, 1)) for row in legend_rows)
            continue
        if not nearby or label in ('legend','schedule','station'):
            crops.append(Crop(b,label))
    # A small isolated raster (including an obscured dimension) needs a positive read.
    if len(raster)==1 and not lines and len(crops)<=12 and cv2.countNonZero(ink)<.15*ink.size:
        points=cv2.findNonZero(ink & mask)
        if points is not None:
            crops=[Crop((rect(points)+(-8,-8,8,8)) & bounds,"annotation")]
    elif len(raster)==1 and (not lines or raster[0].get_area()<.2*bounds.get_area()) and len(crops)<=2:
        crops=[Crop(raster[0],crops[0].category if crops else 'annotation')]
    crops.sort(key=lambda c:(c.category=='annotation',-c.box.width,c.box.y0,c.box.x0))
    return distinct[:4], crops[:8], bool(clipped_legend or len(distinct)>4 or len(crops)>8 or (raster and not crops))

"""Build one Promagtech A3 drawing per configured edgewound coil."""

import argparse
import json
import os
import re
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from math import pi, radians
from pathlib import Path

import numpy as np
from PIL import Image
from reportlab.lib.colors import HexColor, white
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas


ROOT = Path(__file__).resolve().parents[1]
LOGO = ROOT / 'assets' / 'promagtech_logo.png'
MM = 72 / 25.4
PAGE_W, PAGE_H = 420, 297
SCALE = 2
INK = HexColor('#182229')
BLUE = HexColor('#194762')
GRAY = HexColor('#4E616C')
RULE = HexColor('#84949B')
FILL = HexColor('#EEF3F5')
PALE = HexColor('#EAF0F3')
RED = HexColor('#882B2E')


@dataclass(frozen=True)
class Coil:
    number: str
    turns: int
    bore: float
    od: float
    thickness: float
    width: float
    lead_center_distance: float
    projection: float
    solder_length: float
    winding_factor: float
    minimum_height: float | None = None
    maximum_height: float | None = None
    maximum_height_strict: bool = False
    minimum_bore: float | None = None
    maximum_od: float | None = None
    exit_angle: float = 42.0

    @property
    def radius(self):
        return (self.bore + self.od) / 4

    @property
    def lead_x(self):
        return self.lead_center_distance / 2

    @property
    def tip_y(self):
        return self.od / 2 + self.projection

    @property
    def solder_start(self):
        return self.tip_y - self.solder_length

    @property
    def pitch(self):
        return self.thickness * self.winding_factor

    @property
    def height_limit(self):
        return self.turns * self.pitch if self.maximum_height is None else self.maximum_height

    @property
    def height_requirement(self):
        cap = self.upper_height_label
        if self.minimum_height is None:
            return cap
        return f'{self.minimum_height:g} ≤ {cap}'

    @property
    def upper_height_label(self):
        relation = '<' if self.maximum_height_strict else '≤'
        return f'H {relation} {self.height_limit:g}'

    @property
    def axial_centres(self):
        return (self.turns - 1) * self.pitch

    @property
    def height(self):
        # Geometry uses the copper thickness for the first and last faces.
        # The drawing cap allocates a full pitch to every turn.
        return self.axial_centres + self.thickness


def bezier(controls, count=41):
    a, b, c, d = np.asarray(controls, dtype=float)
    t = np.linspace(0, 1, count)[:, None]
    v = 1 - t
    centres = v**3*a + 3*v*v*t*b + 3*v*t*t*c + t**3*d
    tangents = 3*(v*v*(b-a) + 2*v*t*(c-b) + t*t*(d-c))
    tangents /= np.linalg.norm(tangents, axis=1)[:, None]
    return centres, tangents


class CoilMesh:
    """Rectangular strip swept from terminal 1 to terminal 2.

    x is right and y is down in the main view. z runs away from its viewer.
    The winding advances one pitch over the lower sector between the terminal
    transitions. Each turn crosses the coil's upper meridian once. On the
    first and last turn, the strip extends into straight terminals at the
    two axial ends. The local formed transition is a reference profile.
    """

    def __init__(self, coil):
        end = radians(coil.exit_angle)
        start = pi - end
        total_end = end + 2*pi*coil.turns
        angles = np.linspace(start, total_end, (coil.turns * 180) + 1)
        quadrants = np.arange(1, coil.turns*4+1) * (pi/2)
        quadrants = quadrants[(quadrants > start) & (quadrants < total_end)]
        angle = np.unique(np.concatenate((angles, quadrants)))
        centres = coil.radius * np.column_stack((np.cos(angle), np.sin(angle)))
        tangents = np.column_stack((-np.sin(angle), np.cos(angle)))
        lap = np.floor((angle - end) / (2*pi) + 1e-10)
        phase = np.mod(angle - end, 2*pi)
        fraction = np.clip(phase / (start - end), 0, 1)
        axial = coil.pitch * (lap + fraction*fraction*(3 - 2*fraction) - 1)
        # The endpoint lies on a repeat boundary. Set it exactly, avoiding
        # ambiguity from floating-point reduction of the terminal angle.
        axial[0], axial[-1] = 0, coil.axial_centres

        left, left_t = bezier([
            (-coil.lead_x, coil.solder_start),
            (-coil.lead_x, coil.solder_start - 4),
            centres[0] - tangents[0]*3,
            centres[0],
        ])
        right, right_t = bezier([
            centres[-1],
            centres[-1] + tangents[-1]*3,
            (coil.lead_x, coil.solder_start - 4),
            (coil.lead_x, coil.solder_start),
        ])
        left_tip = np.linspace((-coil.lead_x, coil.tip_y), left[0], 14)[:-1]
        right_tip = np.linspace(right[-1], (coil.lead_x, coil.tip_y), 14)[1:]
        path = np.vstack((left_tip, left[:-1], centres, right[1:], right_tip))
        direction = np.vstack((np.tile((0, -1), (len(left_tip), 1)), left_t[:-1],
                               tangents, right_t[1:], np.tile((0, 1), (len(right_tip), 1))))
        z = np.concatenate((np.zeros(len(left_tip) + len(left) - 1), axial,
                            np.full(len(right) - 1 + len(right_tip), coil.axial_centres)))
        half_width = coil.width / 2
        half_thickness = coil.thickness / 2
        outward = np.column_stack((direction[:, 1], -direction[:, 0]))
        inside = path - half_width*outward
        outside = path + half_width*outward
        self.sections = np.stack((np.column_stack((outside, z-half_thickness)),
                                  np.column_stack((inside, z-half_thickness)),
                                  np.column_stack((inside, z+half_thickness)),
                                  np.column_stack((outside, z+half_thickness))), axis=1)
        self.left_finish = len(left_tip)
        self.right_finish = len(self.sections) - len(right_tip) - 1
        self.tangent_sections = dict(zip(np.searchsorted(angle, quadrants) + self.left_finish + len(left)-1,
                                         np.rint(quadrants/(pi/2)).astype(int) % 4))
        assert sum(q == 3 for q in self.tangent_sections.values()) == coil.turns
        self.verify(coil, path, outward, axial)

    def verify(self, coil, path, outward, axial):
        if not np.isclose(coil.od - coil.bore, 2*coil.width, rtol=0, atol=1e-8):
            raise ValueError('Nominal OD minus bore must equal twice the radial wire width.')
        if coil.pitch < coil.thickness:
            raise ValueError('Axial pitch is smaller than the copper thickness.')
        limit_ok = (coil.height < coil.height_limit if coil.maximum_height_strict
                    else coil.height <= coil.height_limit + 1e-9)
        if not limit_ok or (coil.minimum_height is not None and coil.height < coil.minimum_height):
            raise ValueError(f'Modeled axial height {coil.height:g} mm conflicts with {coil.height_requirement}.')
        assert np.all(np.diff(axial) >= -1e-9)
        closest = np.clip(-np.sum(path*outward, axis=1), -coil.width/2, coil.width/2)
        assert np.min(np.linalg.norm(path + closest[:, None]*outward, axis=1)) >= coil.bore/2 - 1e-8
        tips = self.sections[[0, -1]]
        assert np.isclose(np.ptp(tips[:, :, 0].mean(axis=1)), coil.lead_center_distance)
        assert 0 < coil.solder_length <= coil.projection
        solder_boundary = self.sections[[self.left_finish, self.right_finish]]
        assert np.allclose(tips[:, :, 1] - solder_boundary[:, :, 1], coil.solder_length)
        assert np.isclose(np.ptp(self.sections[:, :, 2]), coil.height)

    def faces(self):
        sections = self.sections
        for i in range(len(sections)-1):
            terminal = i < self.left_finish or i >= self.right_finish
            for side in range(4):
                other = (side + 1) % 4
                yield np.asarray([sections[i, side], sections[i+1, side],
                                  sections[i+1, other], sections[i, other]]), terminal
        yield sections[0, ::-1], True
        yield sections[-1], True

    def edges(self):
        yield from (self.sections[:, j] for j in range(4))
        for end in (self.sections[0], self.sections[-1]):
            yield np.vstack((end, end[0]))

    def silhouettes(self, basis):
        for i, quadrant in self.tangent_sections.items():
            if (basis is SIDE and quadrant % 2 == 1) or (basis is BOTTOM and quadrant % 2 == 0):
                yield self.sections[i, [0, 3]], quadrant != 1


def axes(eye, right):
    eye = np.asarray(eye, dtype=float)
    eye /= np.linalg.norm(eye)
    right = np.asarray(right, dtype=float)
    right /= np.linalg.norm(right)
    return np.asarray((right, np.cross(-eye, right), eye))


FRONT = axes((0, 0, -1), (1, 0, 0))
SIDE = axes((1, 0, 0), (0, 0, 1))
BOTTOM = axes((0, 1, 0), (1, 0, 0))
AXONOMETRIC = axes((1, -0.9, -1.42), (1.42, 0, 1))


class Projection:
    """Depth raster for hidden-line removal and for the shaded isometric view."""

    def __init__(self, mesh, basis, pixels_per_mm, shaded=False):
        self.basis = basis
        self.res = pixels_per_mm
        points = mesh.sections @ basis.T
        self.lo = points[:, :, :2].min(axis=(0, 1)) - 0.3
        self.hi = points[:, :, :2].max(axis=(0, 1)) + 0.3
        w, h = np.ceil((self.hi - self.lo)*self.res).astype(int) + 2
        self.depth = np.full((h, w), -np.inf, dtype=np.float32)
        self.rgb = np.full((h, w, 3), 255, dtype=np.uint8) if shaded else None
        light = np.asarray((-0.28, -0.53, -0.80))
        light /= np.linalg.norm(light)
        for face, terminal in mesh.faces():
            p = face @ basis.T
            p[:, :2] = (p[:, :2] - self.lo)*self.res
            if shaded:
                normal = np.cross(face[1]-face[0], face[3]-face[0])
                norm = np.linalg.norm(normal)
                if norm == 0:
                    continue
                normal /= norm
                # Edge ordering is immaterial for the depth comparison.
                if np.dot(normal, basis[2]) < 0:
                    normal = -normal
                diffuse = max(0.0, np.dot(normal, light))
                half_vec = light + basis[2]
                half_vec /= np.linalg.norm(half_vec)
                specular = max(0.0, np.dot(normal, half_vec))**16
                base = np.asarray((164, 176, 184) if terminal else (188, 104, 50))
                rgb = np.clip(base*(0.56 + 0.63*diffuse) + 36*specular, 0, 255)
            else:
                rgb = None
            self.triangle(p[[0, 1, 2]], rgb)
            self.triangle(p[[0, 2, 3]], rgb)

    def triangle(self, p, rgb):
        a, b, c = p
        u, v = b-a, c-a
        det = u[0]*v[1] - u[1]*v[0]
        if abs(det) < 1e-8:
            return
        xmin, ymin = np.floor(p[:, :2].min(axis=0)).astype(int)
        xmax, ymax = np.ceil(p[:, :2].max(axis=0)).astype(int)
        yy, xx = np.ogrid[ymin:ymax+1, xmin:xmax+1]
        dx, dy = xx-a[0], yy-a[1]
        s = (dx*v[1] - dy*v[0])/det
        t = (u[0]*dy - u[1]*dx)/det
        z = a[2] + s*u[2] + t*v[2]
        depth = self.depth[ymin:ymax+1, xmin:xmax+1]
        mask = (s >= -1e-7) & (t >= -1e-7) & (s+t <= 1+1e-7) & (z > depth)
        depth[mask] = z[mask]
        if self.rgb is not None:
            self.rgb[ymin:ymax+1, xmin:xmax+1][mask] = rgb

    def visible_lines(self, edge):
        edge = edge @ self.basis.T
        for a, b in zip(edge[:-1], edge[1:]):
            count = max(2, int(np.linalg.norm(a[:2]-b[:2])*self.res/2) + 1)
            p = np.linspace(a, b, count)
            px, py = np.rint((p[:, :2]-self.lo)*self.res).astype(int).T
            depth = self.depth[py, px]
            # Ignore a background edge falling next to an occluding face.
            near = np.stack([self.depth[py+dy, px+dx]
                             for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1))])
            depth = np.maximum(depth, np.sort(near, axis=0)[1])
            visible = p[:, 2] >= depth - 0.26
            for j in np.flatnonzero(visible[:-1] & visible[1:]):
                if np.linalg.norm(p[j, :2]-p[j+1, :2]) > 1e-6:
                    yield p[j, :2], p[j+1, :2]

    def image(self):
        rgba = np.dstack((self.rgb, np.isfinite(self.depth).astype(np.uint8)*255))
        image = Image.fromarray(rgba, 'RGBA')
        image = image.crop(image.getbbox())
        image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        buffer = BytesIO()
        image.save(buffer, format='PNG')
        buffer.seek(0)
        return ImageReader(buffer), image.size


class Sheet:
    def __init__(self, path, coil, revision, issued, source_note, footer=''):
        self.revision = revision
        self.issued = issued
        self.source_note = source_note
        self.footer = footer
        self.c = Canvas(str(path), pagesize=(PAGE_W*MM, PAGE_H*MM), pageCompression=1)
        self.c.setTitle(f'{coil.number} 扁平线立绕线圈开发图 {self.revision}')
        self.c.setAuthor('深圳市谱磁科技有限公司')
        self.c.setSubject(f'{coil.turns} TS edgewound coil development drawing')
        self.c.setLineJoin(1)
        self.c.setLineCap(0)

    def point(self, x, y):
        return x*MM, (PAGE_H-y)*MM

    def style(self, color=INK, width=0.2, dash=()):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(width*MM)
        self.c.setDash([d*MM for d in dash])

    def line(self, x, y, xx, yy, width=0.2, color=INK, dash=()):
        self.style(color, width, dash)
        self.c.line(*self.point(x, y), *self.point(xx, yy))

    def rect(self, x, y, w, h, fill=None, stroke=INK, width=0.18):
        self.style(stroke or white, width)
        self.c.setFillColor(fill or white)
        self.c.rect(*self.point(x, y+h), w*MM, h*MM, fill=bool(fill), stroke=bool(stroke))

    def text_width(self, text, size, font):
        return sum(pdfmetrics.stringWidth(segment, face, size)
                   for segment, face in self.text_runs(text, font))/MM

    def text_runs(self, text, font):
        glyphs = pdfmetrics.getFont(font).face.charToGlyph
        start = 0
        active = font
        for i, ch in enumerate(text):
            face = font if ord(ch) in glyphs else 'EN'
            if i and face != active:
                yield text[start:i], active
                start = i
            active = face
        if text:
            yield text[start:], active

    def write(self, x, y, value, size, font):
        for segment, face in self.text_runs(value, font):
            self.c.setFont(face, size)
            self.c.drawString(x, y, segment)
            x += pdfmetrics.stringWidth(segment, face, size)

    def text(self, x, y, value, size=8.5, color=INK, align='left', font='CN', bg=False):
        w = self.text_width(value, size, font)
        if align == 'center':
            x -= w/2
        if align == 'right':
            x -= w
        if bg:
            self.rect(x-0.6, y-size/MM+0.3, w+1.2, size/MM, white, None)
        self.c.setFillColor(color)
        self.write(*self.point(x, y), value, size, font)

    def image(self, img, x, y, w, h):
        self.c.drawImage(img, *self.point(x, y+h), w*MM, h*MM,
                         preserveAspectRatio=True, anchor='c', mask='auto')

    def arrow(self, x, y, dx, dy):
        self.c.setFillColor(INK)
        p = self.c.beginPath()
        p.moveTo(*self.point(x, y))
        p.lineTo(*self.point(x+1.8*dx-0.34*dy, y+1.8*dy+0.34*dx))
        p.lineTo(*self.point(x+1.8*dx+0.34*dy, y+1.8*dy-0.34*dx))
        p.close()
        self.c.drawPath(p, fill=1, stroke=0)

    def dim_h(self, x1, x2, y, y1, y2, label):
        for x, origin in ((x1, y1), (x2, y2)):
            if abs(y-origin) > 0.9:
                sign = 1 if y > origin else -1
                self.line(x, origin+sign*0.9, x, y+sign*1.0, 0.14)
        self.line(x1, y, x2, y, 0.14)
        self.arrow(x1, y, 1, 0)
        self.arrow(x2, y, -1, 0)
        self.text((x1+x2)/2, y-1.05, label, 8.6, align='center', bg=True)

    def dim_v(self, y1, y2, x, x1, x2, label, horizontal=False):
        for y, origin in ((y1, x1), (y2, x2)):
            if abs(x-origin) > 0.9:
                sign = 1 if x > origin else -1
                self.line(origin+sign*0.9, y, x+sign*1.0, y, 0.14)
        if y2-y1 < 7:
            self.line(x, y1-4.2, x, y2+4.2, 0.14)
            self.arrow(x, y1, 0, -1)
            self.arrow(x, y2, 0, 1)
        else:
            self.line(x, y1, x, y2, 0.14)
            self.arrow(x, y1, 0, 1)
            self.arrow(x, y2, 0, -1)
        if horizontal:
            self.text(x-1.4, (y1+y2)/2+1.1, label, 8, align='right', bg=True)
        else:
            self.c.saveState()
            self.c.translate(*self.point(x-1.35, (y1+y2)/2))
            self.c.rotate(90)
            self.c.setFillColor(INK)
            self.write(-self.text_width(label, 8.6, 'CN')*MM/2, 0, label, 8.6, 'CN')
            self.c.restoreState()

    def label(self, x, y, cn, en):
        self.text(x, y, cn, 11, BLUE)
        self.text(x, y+4.7, en, 7, GRAY, font='EN')

    def projection(self, mesh, basis, x, y, z_mid):
        view = Projection(mesh, basis, 46)
        offset = (np.asarray((0, 0, z_mid)) @ basis.T)[:2]
        origin = np.asarray((x, y))
        self.style(INK, 0.18 if basis is FRONT else 0.135)
        drawing = self.c.beginPath()
        edges = list(mesh.edges())
        for edge, unobstructed in mesh.silhouettes(basis):
            if unobstructed:
                a, b = (((edge @ basis.T)[:, :2]-offset)*SCALE+origin)
                drawing.moveTo(*self.point(*a))
                drawing.lineTo(*self.point(*b))
            else:
                edges.append(edge)
        for edge in edges:
            previous = None
            for a, b in view.visible_lines(edge):
                a, b = (a-offset)*SCALE+origin, (b-offset)*SCALE+origin
                if previous is None or np.linalg.norm(a-previous) > 0.00001:
                    drawing.moveTo(*self.point(*a))
                drawing.lineTo(*self.point(*b))
                previous = b
        self.c.drawPath(drawing)


def draw_views(s, coil, mesh):
    r = coil.od/2*SCALE
    bore = coil.bore/2*SCALE
    mid = coil.axial_centres/2
    half_h = coil.height/2*SCALE
    # Main view is along the bore, with terminal 1 at the left and nearest
    # the viewer. The right and bottom views follow third-angle projection.
    x, y, side, bottom = 80, 93, 195, 186
    tips = y + coil.tip_y*SCALE
    centre_dash = (4, 1, 0.7, 1)
    hidden = (1.6, 1.1)
    s.label(18, 39.5, '主视图', 'FRONT VIEW  2:1')
    s.label(152, 39.5, '右视图', 'RIGHT VIEW  2:1')
    s.label(18, 164, '底视图', 'BOTTOM VIEW  2:1')
    s.line(x-r-4, y, x+r+4, y, 0.12, RULE, centre_dash)
    s.line(x, y-r-4, x, y+r+4, 0.12, RULE, centre_dash)
    s.projection(mesh, FRONT, x, y, mid)
    s.dim_h(x-bore, x+bore, y, y, y, f'Ø{coil.bore:g}')
    s.dim_v(y-r, y+r, 126, x, x, f'Ø{coil.od:g}')
    left, right = x-coil.lead_x*SCALE, x+coil.lead_x*SCALE
    half_width = coil.width*SCALE/2
    solder_y = y+coil.solder_start*SCALE
    for foot in (left, right):
        s.line(foot-half_width, solder_y, foot+half_width, solder_y, 0.15)
        s.line(foot, solder_y-1, foot, tips+1, 0.12, RULE, centre_dash)
    s.dim_h(left, right, 153, tips, tips, f'{coil.lead_center_distance:g}  两脚中心距')
    s.dim_v(y+r, tips, 34, x, left-half_width, f'{coil.projection:g}  脚长', horizontal=True)
    s.dim_v(solder_y, tips, 116, right+half_width, right+half_width, f'{coil.solder_length:g}')
    s.text(119, (solder_y+tips)/2+1.1, '焊锡长度（两脚）', 8, GRAY)
    s.text(left-3, tips+4.1, '1', 8, BLUE, 'center', 'EN')
    s.text(right+3, tips+4.1, '2', 8, BLUE, 'center', 'EN')

    s.line(side-half_h-7, y, side+half_h+7, y, 0.12, RULE, centre_dash)
    for yy in (y-bore, y+bore):
        s.line(side-half_h, yy, side+half_h, yy, 0.13, GRAY, hidden)
    s.projection(mesh, SIDE, side, y, mid)
    s.dim_h(side-half_h, side+half_h, 50, y-r, y-r, coil.upper_height_label)
    a, b = side-coil.axial_centres, side+coil.axial_centres
    s.dim_h(a, b, 153, tips, tips, f'{coil.axial_centres:g}')
    s.text(side, 160, '两脚轴向中心距', 8.4, GRAY, 'center')

    s.line(x-r-4, bottom, x+r+4, bottom, 0.12, RULE, centre_dash)
    s.line(x, bottom-half_h-4, x, bottom+half_h+4, 0.12, RULE, centre_dash)
    for xx in (x-bore, x+bore):
        s.line(xx, bottom-half_h, xx, bottom+half_h, 0.13, GRAY, hidden)
    s.projection(mesh, BOTTOM, x, bottom, mid)
    for number, end in (('1', mesh.sections[0]), ('2', mesh.sections[-1])):
        ab = ((end @ BOTTOM.T)[:, :2] - (0, mid))*SCALE + (x, bottom)
        xy = ab.min(axis=0)
        w, h = np.ptp(ab, axis=0)
        s.rect(*xy, w, h, FILL, INK, 0.20)
        label_y = xy[1]-2.1 if number == '1' else xy[1]+h+5.1
        s.text(xy[0]+w/2, label_y, number, 8, BLUE, 'center', 'EN')
    s.text(x, 215, '沿两脚端部向线圈看', 8.3, GRAY, 'center')


def draw_wire_and_connections(s, coil):
    s.line(140, 171, 252, 171, 0.15, RULE)
    s.label(151, 177.3, '相邻匝截面', 'ADJACENT TURNS  5:1')
    detail_scale = 5
    x, y = 185, 185
    width, height, pitch = (n*detail_scale for n in (coil.width, coil.thickness, coil.pitch))
    for yy in (y, y+pitch):
        s.rect(x, yy, width, height, FILL, INK, 0.18)
        s.line(x-1.7, yy+height/2, x+width+1.7, yy+height/2, 0.1, RULE, (3, 0.8, 0.6, 0.8))
    s.dim_h(x, x+width, y+pitch+height+6.6, y+pitch+height, y+pitch+height, f'{coil.width:g}  径向')
    s.dim_v(y+height/2, y+height/2+pitch, x-6, x-1.7, x-1.7, f'{coil.pitch:g}')
    s.text(x-12, y+(height+pitch)/2+1, '匝间节距', 8.2, GRAY, 'right')
    s.dim_v(y, y+height, x+width+5, x+width, x+width,
            f'{coil.thickness:g}', horizontal=False)
    s.text(x+width+9, y+height/2+1.1, '轴向', 8.3, GRAY)
    s.text(151, 213, '绕组接线', 8.3, BLUE)
    s.text(179, 213, '1', 8, INK, 'center', 'EN')
    s.text(235, 213, '2', 8, INK, 'center', 'EN')
    s.line(182, 211.6, 192, 211.6, 0.20)
    s.line(222, 211.6, 232, 211.6, 0.20)
    s.style(INK, 0.20)
    p = s.c.beginPath()
    p.moveTo(*s.point(192, 211.6))
    for x in (192, 199.5, 207, 214.5):
        p.curveTo(*s.point(x, 206.6), *s.point(x+7.5, 206.6), *s.point(x+7.5, 211.6))
    s.c.drawPath(p)
    s.text(207, 216.0, f'{coil.turns} TS', 7.2, GRAY, 'center', 'EN')


def draw_axonometric_and_table(s, coil, mesh):
    s.label(268, 39.5, '3D 轴测图', 'AXONOMETRIC  /  NTS')
    projection = Projection(mesh, AXONOMETRIC, 43, shaded=True)
    image, (w, h) = projection.image()
    factor = min(102/w, 92/h)
    s.image(image, 335-w*factor/2, 95-h*factor/2, w*factor, h*factor)
    s.text(335, 145, f'银色为焊锡段  ·  每脚 {coil.solder_length:g} mm', 8, GRAY, 'center')
    s.line(262, 149.5, 407, 149.5, 0.2, RULE)
    s.label(268, 155.5, '绕组与尺寸要求', 'WINDING AND DIMENSIONS')
    x, y = 268, 163.5
    widths = [31, 60, 41]
    bore = f'Ø{coil.bore:g} 名义值'
    od = f'Ø{coil.od:g} 名义值'
    if coil.minimum_bore is not None:
        bore += f' / 实物 > Ø{coil.minimum_bore:g}'
    if coil.maximum_od is not None:
        od += f' / 实物 < Ø{coil.maximum_od:g}'
    height_source = '按匝数计算上限' if coil.maximum_height is None else '指定总厚限值'
    data = [
        ('项目', '图样值／要求', '依据'),
        ('线材', f'{coil.thickness:g} × {coil.width:g} 漆包扁铜线', '线材参数，1 根'),
        ('绕制', f'{coil.turns} TS · 单根单层立绕', '绕组参数'),
        ('内孔', bore, '图样尺寸'),
        ('本体外径', od, '图样尺寸'),
        ('绕后轴向总厚 H', coil.height_requirement, height_source),
        ('主视两脚中心距', f'{coil.lead_center_distance:g}', '本次指定尺寸'),
        ('脚伸出总长', f'{coil.projection:g}（每脚）', '本次指定尺寸'),
        ('焊锡长度', f'{coil.solder_length:g}（每脚）', '自脚端量取'),
        ('轴向排线节距', f'{coil.pitch:g}', f'铜厚 {coil.thickness:g} × 系数 {coil.winding_factor:g}'),
    ]
    rh = 5.6
    for row, values in enumerate(data):
        yy = y + row*rh
        s.rect(x, yy, sum(widths), rh, FILL if row == 0 else None, RULE, 0.15)
        xx = x
        for col, (value, width) in enumerate(zip(values, widths)):
            if col:
                s.line(xx, yy, xx, yy+rh, 0.15, RULE)
            s.text(xx+2, yy+4.0, value, 8.2, BLUE if row == 0 else INK)
            assert s.text_width(value, 8.2, 'CN') < width - 3
            xx += width


def draw_frame(s, coil):
    s.c.saveState()
    s.c.translate(*s.point(209, 132))
    s.c.rotate(26)
    s.c.setFillColor(PALE)
    s.c.setFillAlpha(0.45)
    s.c.setFont('ENB', 60)
    s.c.drawCentredString(0, 0, 'PROMAGTECH')
    s.c.setFont('EN', 13)
    s.c.drawCentredString(0, -23, 'www.promagtech.com')
    s.c.restoreState()

    s.rect(11, 9, 398, 279, None, INK, 0.48)
    s.rect(11, 9, 398, 22, FILL, INK, 0.25)
    s.text(18, 19.2, '扁平线立绕线圈开发图', 19.5, BLUE)
    s.text(18, 26.0, 'EDGEWOUND COIL  /  DEVELOPMENT DRAWING', 8.8, GRAY, font='ENB')
    s.text(401, 19.3, f'{coil.turns} TS', 21, BLUE, 'right', 'ENB')
    s.text(401, 26.0, f'{coil.number}  /  {s.revision}', 8.8, GRAY, 'right', 'ENB')
    s.line(262, 31, 262, 221, 0.22, RULE)
    s.line(11, 221, 409, 221, 0.25)
    s.line(11, 253, 409, 253, 0.25)
    s.line(11, 281.5, 409, 281.5, 0.25)
    if s.footer:
        s.text(210, 286.4, s.footer, 9, RED, 'center')


def draw_notes_and_title(s, coil):
    s.text(18, 227.7, '试制技术要求', 10, BLUE)
    s.text(61, 227.7, 'PROTOTYPE NOTES', 7.5, GRAY, font='ENB')
    s.text(402, 227.7, s.source_note, 7.7, GRAY, 'right')
    thickness_note = (f'绕后轴向总厚上限按 {coil.pitch:g} mm/匝 × {coil.turns} 匝计算。'
                      if coil.maximum_height is None else '绕后轴向总厚按图样限值验收。')
    notes = (
        '1.  两脚从线圈轴向两端引出，脚端平直，无附加折弯。脚长以本体外圆下切线为基准，焊锡长度从脚端沿脚长方向量取。',
        f'2.  {thickness_note}两脚轴向中心距按首末匝中心距计算。',
        '3.  按绕制后的成品本体验收内孔、外径与轴向总厚。出线过渡及未注尺寸公差待样件确认。',
    )
    for i, value in enumerate(notes):
        s.text(18, 234.7+i*6.0, value, 8.6)

    s.line(163, 253, 163, 281.5, 0.22)
    s.line(305, 253, 305, 281.5, 0.22)
    s.line(163, 267.25, 409, 267.25, 0.2)
    s.image(str(LOGO), 17.5, 256.8, 42, 20.7)
    s.text(64, 264.9, '深圳市谱磁科技有限公司', 12, BLUE)
    s.text(64, 272.8, 'www.promagtech.com', 9, GRAY, font='EN')
    s.text(169, 258.5, '图号  DRAWING NO.', 7.7, GRAY)
    s.text(169, 264.3, coil.number, 13, BLUE, font='ENB')
    s.text(169, 272.7, '名称  DESCRIPTION', 7.7, GRAY)
    s.text(169, 278.5, f'扁平线立绕线圈  ·  {coil.turns} TS', 10.5)

    s.line(340, 253, 340, 267.25, 0.2)
    s.line(373, 253, 373, 267.25, 0.2)
    for x, name, value in [(309, '版次 / 页次', f'{s.revision}  /  1/1'),
                           (344, '日期', s.issued), (377, '审核 / 核准', '待审 / 待审')]:
        s.text(x, 258.5, name, 7.5, GRAY)
        s.text(x, 264.2, value, 8.6)
    s.text(309, 272.7, '单位 / 比例 / 投影', 7.5, GRAY)
    s.text(309, 278.5, 'mm  /  2:1（另注除外）  /  第三角法', 8.2)
    s.text(299, 278.5, 'A3  ·  试制待审', 8, RED, 'right')


def read_parameters(path):
    config = json.loads(path.read_text(encoding='utf-8-sig'))
    revision = config['revision']
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9-]*', revision):
        raise ValueError('Use a revision such as A0 or P2.')
    issued = date.fromisoformat(config['date']).isoformat()
    source_note = config.get('source_note', '依据本次绕组参数及样件外形')
    footer = config.get('footer', '')
    shared = config.get('shared', {})
    coils = [Coil(**(shared | fields)) for fields in config['coils']]
    if not coils or len({coil.number for coil in coils}) != len(coils):
        raise ValueError('Provide at least one coil, with a distinct drawing number for each.')
    for coil in coils:
        if not re.fullmatch(r'PMT-[A-Za-z0-9-]+', coil.number):
            raise ValueError(f'Invalid PMT drawing number: {coil.number}')
        if type(coil.turns) is not int or coil.turns < 2:
            raise ValueError(f'{coil.number}: this layout requires at least two turns.')
        sizes = (coil.bore, coil.od, coil.thickness, coil.width, coil.lead_center_distance,
                 coil.projection, coil.solder_length, coil.winding_factor)
        if not all(np.isfinite(value) and value > 0 for value in sizes):
            raise ValueError(f'{coil.number}: nominal dimensions and winding factor must be positive.')
        if coil.solder_length > coil.projection:
            raise ValueError(f'{coil.number}: solder length exceeds lead projection.')
        if not 0 < coil.exit_angle < 90:
            raise ValueError(f'{coil.number}: exit angle must be between 0 and 90 degrees.')
    return coils, revision, issued, source_note, footer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('parameters', type=Path, help='JSON file containing drawing parameters')
    parser.add_argument('--output', required=True, type=Path, help='Destination for the PDF files')
    parser.add_argument('--font-dir', type=Path,
                        default=Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts')
    parser.add_argument('--footer', default=None,
                        help='Footer text such as a confidentiality marking; empty string omits it; overrides JSON')
    args = parser.parse_args()
    try:
        coils, revision, issued, source_note, footer = read_parameters(args.parameters)
    except (OSError, TypeError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    if args.footer is not None:
        footer = args.footer
    for name, filename in (('CN', 'simhei.ttf'), ('EN', 'arial.ttf'), ('ENB', 'arialbd.ttf')):
        pdfmetrics.registerFont(TTFont(name, str(args.font_dir / filename)))

    drawings = []
    for coil in coils:
        try:
            drawings.append((coil, CoilMesh(coil)))
        except (ValueError, AssertionError) as exc:
            parser.error(f'{coil.number}: {exc or "nominal dimensions do not fit the reference exit geometry"}')
    args.output.mkdir(parents=True, exist_ok=True)
    for coil, mesh in drawings:
        path = args.output / f'{coil.number}_{revision}.pdf'
        sheet = Sheet(path, coil, revision, issued, source_note, footer)
        draw_frame(sheet, coil)
        draw_views(sheet, coil, mesh)
        draw_wire_and_connections(sheet, coil)
        draw_axonometric_and_table(sheet, coil, mesh)
        draw_notes_and_title(sheet, coil)
        sheet.c.showPage()
        sheet.c.save()
        print(f'{path.name}  H_max={coil.height_limit:g}  P={coil.pitch:g}  S={coil.axial_centres:g}')


if __name__ == '__main__':
    main()

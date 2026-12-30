"""Physically based materials for the scene, built from Blender shader nodes.

No texture files are needed: concrete, steel, glass, asphalt, soil, water and the
rest are procedural, with enough variation (noise in colour and roughness, a little
bump) that surfaces do not read as flat CG colours.
"""

from __future__ import annotations

from typing import Any

_cache: dict[str, Any] = {}
#: Photo textures to use where they were fetched (see assets.fetch_textures): role -> maps.
TEXTURES: dict[str, dict[str, str]] = {}
#: How many metres one repeat of each texture covers.
TEXTURE_SIZE = {"gravel": 3.0, "soil": 4.0, "concrete": 2.5, "concrete_fresh": 2.5, "asphalt": 4.0,
                "formwork": 2.4}


def _principled(name: str):
    import bpy
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nodes = m.node_tree.nodes
    bsdf = nodes.get("Principled BSDF")
    return m, bsdf, m.node_tree


def _noise_mix(tree, bsdf, c1, c2, scale=6.0, detail=8.0, rough=(0.6, 0.9), bump=0.15):
    n = tree.nodes
    tex_coord = n.new("ShaderNodeTexCoord")
    noise = n.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = scale
    noise.inputs["Detail"].default_value = detail
    tree.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
    ramp = n.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (*c1, 1)
    ramp.color_ramp.elements[1].color = (*c2, 1)
    tree.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    tree.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    rr = n.new("ShaderNodeMapRange")
    rr.inputs["To Min"].default_value, rr.inputs["To Max"].default_value = rough
    tree.links.new(noise.outputs["Fac"], rr.inputs["Value"])
    tree.links.new(rr.outputs["Result"], bsdf.inputs["Roughness"])
    if bump:
        b = n.new("ShaderNodeBump")
        b.inputs["Strength"].default_value = bump
        fine = n.new("ShaderNodeTexNoise")
        fine.inputs["Scale"].default_value = scale * 12
        tree.links.new(tex_coord.outputs["Object"], fine.inputs["Vector"])
        tree.links.new(fine.outputs["Fac"], b.inputs["Height"])
        tree.links.new(b.outputs["Normal"], bsdf.inputs["Normal"])


#: Ground seen from a drone is never one even colour: wide damp and dry patches, worn tracks,
#: spilt sand. (low, high) brightness the photo texture is scaled between, over blotches this many
#: metres across.
MACRO = {"gravel": (0.62, 1.18, 18.0), "soil": (0.7, 1.15, 12.0), "asphalt": (0.75, 1.12, 22.0), "asphalt_road": (0.75, 1.12, 22.0),
         "concrete": (0.68, 1.0, 20.0)}


def _macro(tree, tc, colour, low: float, high: float, across: float):
    """``colour`` scaled by large soft blotches (two noises, ``across`` metres and a third of it)."""
    n, ln = tree.nodes, tree.links
    big = n.new("ShaderNodeTexNoise")
    big.inputs["Scale"].default_value = 1.0 / across
    big.inputs["Detail"].default_value = 3.0
    small = n.new("ShaderNodeTexNoise")
    small.inputs["Scale"].default_value = 3.0 / across
    small.inputs["Detail"].default_value = 6.0
    for t in (big, small):
        ln.new(tc.outputs["Object"], t.inputs["Vector"])
    both = n.new("ShaderNodeMix")
    both.data_type = "FLOAT"
    both.inputs["Factor"].default_value = 0.35
    ln.new(big.outputs["Fac"], both.inputs["A"])
    ln.new(small.outputs["Fac"], both.inputs["B"])
    ramp = n.new("ShaderNodeMapRange")
    ramp.inputs["From Min"].default_value = 0.3
    ramp.inputs["From Max"].default_value = 0.7
    ramp.inputs["To Min"].default_value = low
    ramp.inputs["To Max"].default_value = high
    ln.new(both.outputs["Result"], ramp.inputs["Value"])
    mul = n.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    mul.inputs["Factor"].default_value = 1.0
    ln.new(colour, mul.inputs["A"])
    comb = n.new("ShaderNodeCombineColor")
    for k in ("Red", "Green", "Blue"):
        ln.new(ramp.outputs["Result"], comb.inputs[k])
    ln.new(comb.outputs["Color"], mul.inputs["B"])
    return mul.outputs["Result"]


def _textured(name: str, maps: dict[str, str], size: float, tint: tuple | None = None):
    """A material from photo maps, projected on all six sides in world metres (no UVs needed)."""
    import bpy
    m, bsdf, tree = _principled("st_" + name)
    n = tree.nodes
    tc = n.new("ShaderNodeTexCoord")
    mp = n.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1 / size, 1 / size, 1 / size)
    tree.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    def image(key: str, colour: bool):
        t = n.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(maps[key], check_existing=True)
        if not colour:
            t.image.colorspace_settings.name = "Non-Color"
        t.projection = "BOX"
        t.projection_blend = 0.25
        tree.links.new(mp.outputs["Vector"], t.inputs["Vector"])
        return t

    diff = image("diff", True)
    colour = diff.outputs["Color"]
    if tint:
        mix = n.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs["Factor"].default_value = 1.0
        tree.links.new(colour, mix.inputs["A"])
        mix.inputs["B"].default_value = (*tint, 1)
        colour = mix.outputs["Result"]
    if name in MACRO:
        colour = _macro(tree, tc, colour, *MACRO[name])
    tree.links.new(colour, bsdf.inputs["Base Color"])
    tree.links.new(image("rough", False).outputs["Color"], bsdf.inputs["Roughness"])
    nm = n.new("ShaderNodeNormalMap")
    nm.inputs["Strength"].default_value = 0.8
    tree.links.new(image("nor", False).outputs["Color"], nm.inputs["Color"])
    tree.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def _facade_real(tree, bsdf) -> None:
    """The rebuilt neighbours: each face's wall and roof colours (sampled from Google's photos of
    that building) on rendered plaster, with a floor every 3.2 m and a window bay every 3 m.
    Reads the face attributes ``wall``, ``roof`` and ``base`` that scene.rebuild_near writes."""
    n, ln = tree.nodes, tree.links

    def attr(name):
        a = n.new("ShaderNodeAttribute")
        a.attribute_name = name
        return a

    def math(op, a, b=None, value=None):
        m = n.new("ShaderNodeMath")
        m.operation = op
        ln.new(a, m.inputs[0]) if not isinstance(a, float) else m.inputs[0].__setattr__("default_value", a)
        if b is not None:
            if isinstance(b, float):
                m.inputs[1].default_value = b
            else:
                ln.new(b, m.inputs[1])
        return m.outputs[0]

    def mix(fac, a, b):
        m = n.new("ShaderNodeMix")
        m.data_type = "RGBA"
        ln.new(fac, m.inputs["Factor"])
        for sock, v in (("A", a), ("B", b)):
            if isinstance(v, tuple):
                m.inputs[sock].default_value = (*v, 1.0)
            else:
                ln.new(v, m.inputs[sock])
        return m.outputs["Result"]

    geo = n.new("ShaderNodeNewGeometry")
    pos = n.new("ShaderNodeSeparateXYZ")
    ln.new(geo.outputs["Position"], pos.inputs[0])
    nor = n.new("ShaderNodeSeparateXYZ")
    ln.new(geo.outputs["Normal"], nor.inputs[0])
    wall, roof, base, top = attr("wall"), attr("roof"), attr("base"), attr("top")
    rel = math("SUBTRACT", pos.outputs["Z"], base.outputs["Fac"])
    storey = math("FRACT", math("DIVIDE", rel, 3.2))
    nx = math("ABSOLUTE", nor.outputs["X"])
    ny = math("ABSOLUTE", nor.outputs["Y"])
    side = math("GREATER_THAN", nx, ny)                     # facing ±X: windows run along Y
    u = math("ADD", math("MULTIPLY", pos.outputs["Y"], side),
             math("MULTIPLY", pos.outputs["X"], math("SUBTRACT", 1.0, side)))
    bay = math("FRACT", math("DIVIDE", u, 3.0))
    win = math("MULTIPLY", math("GREATER_THAN", bay, 0.2), math("LESS_THAN", bay, 0.8))
    win = math("MULTIPLY", win, math("GREATER_THAN", storey, 0.3))
    win = math("MULTIPLY", win, math("LESS_THAN", storey, 0.85))
    win = math("MULTIPLY", win, math("GREATER_THAN", rel, 0.9))
    win = math("MULTIPLY", win, math("LESS_THAN", pos.outputs["Z"], math("SUBTRACT", top.outputs["Fac"], 0.4)))
    is_roof = math("GREATER_THAN", math("ABSOLUTE", nor.outputs["Z"]), 0.6)
    win = math("MULTIPLY", win, math("SUBTRACT", 1.0, is_roof))
    slab = math("MULTIPLY", math("LESS_THAN", storey, 0.07), math("SUBTRACT", 1.0, is_roof))
    noise = n.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 0.6
    noise.inputs["Detail"].default_value = 8
    ln.new(geo.outputs["Position"], noise.inputs["Vector"])
    grain = n.new("ShaderNodeMapRange")
    grain.inputs["To Min"].default_value = 0.85
    grain.inputs["To Max"].default_value = 1.1
    ln.new(noise.outputs["Fac"], grain.inputs["Value"])
    surface = mix(is_roof, wall.outputs["Color"], roof.outputs["Color"])
    shade = n.new("ShaderNodeMix")
    shade.data_type = "RGBA"
    shade.blend_type = "MULTIPLY"
    shade.inputs["Factor"].default_value = 1.0
    ln.new(surface, shade.inputs["A"])
    ln.new(grain.outputs["Result"], shade.inputs["B"])
    banded = mix(math("MULTIPLY", slab, 0.35), shade.outputs["Result"], (0.1, 0.1, 0.1))
    colour = mix(win, banded, (0.035, 0.045, 0.055))
    ln.new(colour, bsdf.inputs["Base Color"])
    rough = n.new("ShaderNodeMapRange")
    rough.inputs["To Min"].default_value = 0.85
    rough.inputs["To Max"].default_value = 0.06
    ln.new(win, rough.inputs["Value"])
    ln.new(rough.outputs["Result"], bsdf.inputs["Roughness"])
    spec = n.new("ShaderNodeMapRange")
    spec.inputs["To Min"].default_value = 0.3
    spec.inputs["To Max"].default_value = 1.0
    ln.new(win, spec.inputs["Value"])
    if "Specular IOR Level" in bsdf.inputs:
        ln.new(spec.outputs["Result"], bsdf.inputs["Specular IOR Level"])
    bump = n.new("ShaderNodeBump")                          # windows set back in the wall
    bump.inputs["Strength"].default_value = 0.6
    bump.inputs["Distance"].default_value = 0.15
    ln.new(math("SUBTRACT", 1.0, math("MAXIMUM", win, math("MULTIPLY", slab, -1.0))), bump.inputs["Height"])
    ln.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def _sea(tree, bsdf) -> None:
    """The open sea as a drone sees it: never one flat blue. Long wind swell, choppy wavelets on
    it and a fine ripple (three bumps in metres, so they hold from the near water to the far),
    broad darker and lighter patches where wind and depth change it, and the sky mirrored in it
    as real water mirrors it (full Fresnel reflection: darker at our feet, pale toward the
    horizon), with the sun broken into glitter by the waves rather than one blinding spot.
    It stays a little clear near the surface, so piles are seen going down into it."""
    n, ln = tree.nodes, tree.links
    tc = n.new("ShaderNodeTexCoord")
    # where the wind blows: the swell and its streaks run one way
    wind = n.new("ShaderNodeMapping")
    wind.inputs["Rotation"].default_value = (0.0, 0.0, 0.6)
    ln.new(tc.outputs["Object"], wind.inputs["Vector"])
    swell = n.new("ShaderNodeTexWave")
    swell.wave_type = "BANDS"
    swell.bands_direction = "X"
    swell.inputs["Scale"].default_value = 1.0 / 45.0
    swell.inputs["Distortion"].default_value = 6.0
    swell.inputs["Detail"].default_value = 4.0
    swell.inputs["Detail Scale"].default_value = 1.5
    ln.new(wind.outputs["Vector"], swell.inputs["Vector"])
    chop = n.new("ShaderNodeTexNoise")
    chop.inputs["Scale"].default_value = 1.0 / 6.0
    chop.inputs["Detail"].default_value = 8.0
    chop.inputs["Roughness"].default_value = 0.6
    ln.new(wind.outputs["Vector"], chop.inputs["Vector"])
    ripple = n.new("ShaderNodeTexNoise")
    ripple.inputs["Scale"].default_value = 0.9
    ripple.inputs["Detail"].default_value = 4.0
    ln.new(tc.outputs["Object"], ripple.inputs["Vector"])
    normal = None
    for tex, out, strength, dist in ((swell, "Fac", 0.22, 0.6), (chop, "Fac", 0.22, 0.25), (ripple, "Fac", 0.1, 0.05)):
        b = n.new("ShaderNodeBump")
        b.inputs["Strength"].default_value = strength
        b.inputs["Distance"].default_value = dist
        ln.new(tex.outputs[out], b.inputs["Height"])
        if normal is not None:
            ln.new(normal, b.inputs["Normal"])
        normal = b.outputs["Normal"]
    ln.new(normal, bsdf.inputs["Normal"])
    # the water's own colour: deep Mediterranean blue in broad patches, lighter where the
    # wind roughens it, a few hundred metres across
    patch = n.new("ShaderNodeTexNoise")
    patch.inputs["Scale"].default_value = 1.0 / 260.0
    patch.inputs["Detail"].default_value = 5.0
    ln.new(tc.outputs["Object"], patch.inputs["Vector"])
    streak = n.new("ShaderNodeMapping")
    streak.inputs["Scale"].default_value = (1.0, 0.18, 1.0)
    ln.new(wind.outputs["Vector"], streak.inputs["Vector"])
    lines = n.new("ShaderNodeTexNoise")
    lines.inputs["Scale"].default_value = 1.0 / 30.0
    lines.inputs["Detail"].default_value = 3.0
    ln.new(streak.outputs["Vector"], lines.inputs["Vector"])
    both = n.new("ShaderNodeMix")
    both.data_type = "FLOAT"
    both.inputs["Factor"].default_value = 0.3
    ln.new(patch.outputs["Fac"], both.inputs["A"])
    ln.new(lines.outputs["Fac"], both.inputs["B"])
    ramp = n.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.3
    ramp.color_ramp.elements[0].color = (0.006, 0.030, 0.052, 1)
    ramp.color_ramp.elements[1].position = 0.72
    ramp.color_ramp.elements[1].color = (0.016, 0.068, 0.098, 1)
    ln.new(both.outputs["Result"], ramp.inputs["Fac"])
    ln.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    # rougher where the wind roughens it: glitter, not a mirror
    rough = n.new("ShaderNodeMapRange")
    rough.inputs["To Min"].default_value = 0.07
    rough.inputs["To Max"].default_value = 0.17
    ln.new(both.outputs["Result"], rough.inputs["Value"])
    ln.new(rough.outputs["Result"], bsdf.inputs["Roughness"])
    bsdf.inputs["IOR"].default_value = 1.333
    bsdf.inputs["Specular IOR Level"].default_value = 0.5
    out = next(nd for nd in n if nd.type == "OUTPUT_MATERIAL")
    clear = n.new("ShaderNodeBsdfTransparent")
    clear.inputs["Color"].default_value = (0.35, 0.62, 0.66, 1)
    mix = n.new("ShaderNodeMixShader")
    mix.inputs["Fac"].default_value = 0.2
    ln.new(bsdf.outputs["BSDF"], mix.inputs[1])
    ln.new(clear.outputs["BSDF"], mix.inputs[2])
    ln.new(mix.outputs["Shader"], out.inputs["Surface"])


JOINTED = ("concrete", "concrete_old", "concrete_fresh")


def _joints(tree, bsdf, bay: float = 6.0) -> None:
    """A cast deck or slab seen from above is never one even sheet: it is laid in bays with sawn
    joints, the joints hold dirt, and some bays are a shade lighter or darker than the next.
    Only on faces looking up (walls and piles are left as they are), in world metres."""
    n, ln = tree.nodes, tree.links
    sock = bsdf.inputs["Base Color"]
    if not sock.links:
        return
    colour = sock.links[0].from_socket
    geo = n.new("ShaderNodeNewGeometry")
    br = n.new("ShaderNodeTexBrick")
    br.offset = 0.0
    br.squash = 1.0
    br.inputs["Scale"].default_value = 1.0
    br.inputs["Brick Width"].default_value = bay
    br.inputs["Row Height"].default_value = bay
    br.inputs["Mortar Size"].default_value = 0.035
    br.inputs["Mortar Smooth"].default_value = 0.4
    br.inputs["Bias"].default_value = 0.0
    # a working deck in the sun is a mid grey with dust and wear, never the near-white of a fresh
    # sample: its top faces are taken down here (the bays a little apart, the joints darker still)
    br.inputs["Color1"].default_value = (0.74, 0.73, 0.71, 1)
    br.inputs["Color2"].default_value = (0.66, 0.65, 0.62, 1)
    br.inputs["Mortar"].default_value = (0.42, 0.41, 0.39, 1)
    ln.new(geo.outputs["Position"], br.inputs["Vector"])
    sep = n.new("ShaderNodeSeparateXYZ")
    ln.new(geo.outputs["Normal"], sep.inputs["Vector"])
    up = n.new("ShaderNodeMapRange")
    up.inputs["From Min"].default_value = 0.6
    up.inputs["From Max"].default_value = 0.9
    ln.new(sep.outputs["Z"], up.inputs["Value"])
    mul = n.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    ln.new(up.outputs["Result"], mul.inputs["Factor"])
    ln.new(colour, mul.inputs["A"])
    ln.new(br.outputs["Color"], mul.inputs["B"])
    ln.new(mul.outputs["Result"], sock)


def _boulders(tree, bsdf, size: float = 2.2) -> None:
    """Armour stone as it is: separate boulders about ``size`` metres across, each its own shade,
    rounded on top with dark gaps between them (a Voronoi cell per stone, as a bump and a tint),
    in world metres so the stones run on across blocks."""
    n, ln = tree.nodes, tree.links
    sock = bsdf.inputs["Base Color"]
    if not sock.links:
        return
    colour = sock.links[0].from_socket
    geo = n.new("ShaderNodeNewGeometry")
    # stones are not polygons: warp the cells with a little noise
    warp = n.new("ShaderNodeTexNoise")
    warp.inputs["Scale"].default_value = 0.9
    warp.inputs["Detail"].default_value = 3.0
    ln.new(geo.outputs["Position"], warp.inputs["Vector"])
    pos = n.new("ShaderNodeVectorMath")
    pos.operation = "MULTIPLY_ADD"
    pos.inputs[1].default_value = (0.7, 0.7, 0.7)
    ln.new(warp.outputs["Color"], pos.inputs[0])
    ln.new(geo.outputs["Position"], pos.inputs[2])
    cell = n.new("ShaderNodeTexVoronoi")
    cell.feature = "F1"
    cell.inputs["Scale"].default_value = 1.0 / size
    cell.inputs["Randomness"].default_value = 0.9
    ln.new(pos.outputs["Vector"], cell.inputs["Vector"])
    edge = n.new("ShaderNodeTexVoronoi")
    edge.feature = "DISTANCE_TO_EDGE"
    edge.inputs["Scale"].default_value = 1.0 / size
    edge.inputs["Randomness"].default_value = 0.9
    ln.new(pos.outputs["Vector"], edge.inputs["Vector"])
    # each stone a shade of its own
    shade = n.new("ShaderNodeMapRange")
    shade.inputs["To Min"].default_value = 0.72
    shade.inputs["To Max"].default_value = 1.18
    ln.new(cell.outputs["Color"], shade.inputs["Value"])
    gap = n.new("ShaderNodeMapRange")               # dark in the gaps between stones
    gap.inputs["From Min"].default_value = 0.0
    gap.inputs["From Max"].default_value = 0.07
    gap.inputs["To Min"].default_value = 0.5
    gap.inputs["To Max"].default_value = 1.0
    ln.new(edge.outputs["Distance"], gap.inputs["Value"])
    both = n.new("ShaderNodeMath")
    both.operation = "MULTIPLY"
    ln.new(shade.outputs["Result"], both.inputs[0])
    ln.new(gap.outputs["Result"], both.inputs[1])
    tint = n.new("ShaderNodeMix")
    tint.data_type = "RGBA"
    tint.blend_type = "MULTIPLY"
    tint.inputs["Factor"].default_value = 1.0
    comb = n.new("ShaderNodeCombineColor")
    for k in ("Red", "Green", "Blue"):
        ln.new(both.outputs["Value"], comb.inputs[k])
    ln.new(colour, tint.inputs["A"])
    ln.new(comb.outputs["Color"], tint.inputs["B"])
    ln.new(tint.outputs["Result"], sock)
    # rounded stones: the distance to the edge as height
    hump = n.new("ShaderNodeMath")
    hump.operation = "POWER"
    hump.inputs[1].default_value = 0.5
    ln.new(edge.outputs["Distance"], hump.inputs[0])
    b = n.new("ShaderNodeBump")
    b.inputs["Strength"].default_value = 0.9
    b.inputs["Distance"].default_value = 0.6
    ln.new(hump.outputs["Value"], b.inputs["Height"])
    ns = bsdf.inputs["Normal"]
    if ns.links:
        ln.new(ns.links[0].from_socket, b.inputs["Normal"])
    ln.new(b.outputs["Normal"], ns)


def land_cover(img, r: float):
    """Open ground from a cover mask (``img``: red = trees and green fields, green = paving,
    mapped over the square of half-size ``r``): soil, olive green and worn grey, each with its
    own grain, meeting in soft edges broken up by noise."""
    import bpy
    m, bsdf, tree = _principled("st_land_cover")
    n, ln = tree.nodes, tree.links
    tc = n.new("ShaderNodeTexCoord")
    mp = n.new("ShaderNodeMapping")
    mp.inputs["Location"].default_value = (0.5, 0.5, 0.0)
    mp.inputs["Scale"].default_value = (0.5 / r, 0.5 / r, 1.0)
    ln.new(tc.outputs["Object"], mp.inputs["Vector"])
    tx = n.new("ShaderNodeTexImage")
    tx.image = img
    tx.interpolation = "Linear"
    tx.extension = "CLIP"
    ln.new(mp.outputs["Vector"], tx.inputs["Vector"])
    sep = n.new("ShaderNodeSeparateColor")
    ln.new(tx.outputs["Color"], sep.inputs["Color"])
    wob = n.new("ShaderNodeTexNoise")
    wob.inputs["Scale"].default_value = 0.4
    wob.inputs["Detail"].default_value = 6
    ln.new(tc.outputs["Object"], wob.inputs["Vector"])

    def edge(chan):
        add = n.new("ShaderNodeMath")
        add.operation = "ADD"
        ln.new(chan, add.inputs[0])
        sub = n.new("ShaderNodeMath")
        sub.operation = "MULTIPLY_ADD"
        ln.new(wob.outputs["Fac"], sub.inputs[0])
        sub.inputs[1].default_value = 0.5
        sub.inputs[2].default_value = -0.25
        ln.new(sub.outputs[0], add.inputs[1])
        mr = n.new("ShaderNodeMapRange")
        mr.interpolation_type = "SMOOTHSTEP"
        mr.inputs["From Min"].default_value = 0.4
        mr.inputs["From Max"].default_value = 0.6
        ln.new(add.outputs[0], mr.inputs["Value"])
        return mr.outputs["Result"]

    def grain(c1, c2, scale):
        nz = n.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = scale
        nz.inputs["Detail"].default_value = 8
        ln.new(tc.outputs["Object"], nz.inputs["Vector"])
        rp = n.new("ShaderNodeValToRGB")
        rp.color_ramp.elements[0].color = (*c1, 1)
        rp.color_ramp.elements[1].color = (*c2, 1)
        ln.new(nz.outputs["Fac"], rp.inputs["Fac"])
        return rp.outputs["Color"]

    soil = grain((0.27, 0.20, 0.12), (0.38, 0.30, 0.19), 0.06)
    green = grain((0.045, 0.075, 0.025), (0.11, 0.15, 0.055), 0.35)
    paved = grain((0.15, 0.13, 0.10), (0.23, 0.21, 0.17), 0.08)
    a = n.new("ShaderNodeMix")
    a.data_type = "RGBA"
    ln.new(edge(sep.outputs["Red"]), a.inputs["Factor"])
    ln.new(soil, a.inputs["A"])
    ln.new(green, a.inputs["B"])
    b = n.new("ShaderNodeMix")
    b.data_type = "RGBA"
    ln.new(edge(sep.outputs["Green"]), b.inputs["Factor"])
    ln.new(a.outputs["Result"], b.inputs["A"])
    ln.new(paved, b.inputs["B"])
    ln.new(b.outputs["Result"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.92
    bsdf.inputs["Specular IOR Level"].default_value = 0.08
    bump = n.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    fine = n.new("ShaderNodeTexNoise")
    fine.inputs["Scale"].default_value = 2.0
    ln.new(tc.outputs["Object"], fine.inputs["Vector"])
    ln.new(fine.outputs["Fac"], bump.inputs["Height"])
    ln.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def get(name: str):
    """A material by its role, made once."""
    if name in _cache:
        return _cache[name]
    role = {"concrete_fresh": "concrete", "asphalt_road": "asphalt"}.get(name, name)
    tint = {"concrete_fresh": (0.6, 0.6, 0.59), "concrete": (0.58, 0.57, 0.55), "asphalt_road": (0.45, 0.45, 0.47)}.get(name)
    if role in TEXTURES:
        try:
            m = _textured(name, TEXTURES[role], TEXTURE_SIZE.get(name, 3.0), tint)
            if name in JOINTED:
                _joints(m.node_tree, m.node_tree.nodes.get("Principled BSDF"))
            if SEA_Z is not None and name in WATERLINE:
                _waterline(m.node_tree, m.node_tree.nodes.get("Principled BSDF"), SEA_Z)
            _cache[name] = m
            return m
        except Exception:                                 # noqa: BLE001 - procedural below
            pass
    m, bsdf, tree = _principled("st_" + name)
    if name == "concrete":
        # plain cast concrete: an even light grey with faint blotches, no pattern
        _noise_mix(tree, bsdf, (0.38, 0.37, 0.35), (0.45, 0.44, 0.41), scale=0.6, detail=4, rough=(0.8, 0.92), bump=0.04)
    elif name == "concrete_old":
        # forty years at sea: weathered grey, darker and greener low down, rust-streaked in places
        _noise_mix(tree, bsdf, (0.30, 0.30, 0.28), (0.44, 0.43, 0.40), scale=0.9, detail=10, rough=(0.8, 0.95), bump=0.12)
    elif name == "rock":
        # armour stone: limestone boulders, light grey-beige with dark gaps
        _noise_mix(tree, bsdf, (0.20, 0.19, 0.17), (0.52, 0.49, 0.43), scale=1.2, detail=6, rough=(0.85, 1.0), bump=1.2)
    elif name == "concrete_fresh":
        _noise_mix(tree, bsdf, (0.36, 0.36, 0.35), (0.40, 0.40, 0.39), scale=0.8, detail=4, rough=(0.45, 0.7), bump=0.03)
    elif name == "steel":
        bsdf.inputs["Base Color"].default_value = (0.32, 0.34, 0.36, 1)
        bsdf.inputs["Metallic"].default_value = 0.9
        bsdf.inputs["Roughness"].default_value = 0.4
    elif name == "steel_red":           # primed steel
        _noise_mix(tree, bsdf, (0.35, 0.08, 0.05), (0.45, 0.12, 0.07), scale=8, rough=(0.5, 0.7), bump=0.05)
    elif name == "glass":
        bsdf.inputs["Base Color"].default_value = (0.55, 0.65, 0.68, 1)
        bsdf.inputs["Metallic"].default_value = 0.0
        bsdf.inputs["Roughness"].default_value = 0.03
        bsdf.inputs["Transmission Weight"].default_value = 0.85
        bsdf.inputs["IOR"].default_value = 1.5
    elif name == "mullion":
        bsdf.inputs["Base Color"].default_value = (0.18, 0.19, 0.2, 1)
        bsdf.inputs["Metallic"].default_value = 0.8
        bsdf.inputs["Roughness"].default_value = 0.35
    elif name == "wood":
        _noise_mix(tree, bsdf, (0.30, 0.18, 0.09), (0.42, 0.26, 0.13), scale=20, rough=(0.5, 0.7), bump=0.05)
    elif name == "soil":
        _noise_mix(tree, bsdf, (0.27, 0.20, 0.14), (0.40, 0.31, 0.22), scale=0.4, detail=12, rough=(0.85, 1.0), bump=0.4)
    elif name == "gravel":
        _noise_mix(tree, bsdf, (0.26, 0.24, 0.21), (0.38, 0.35, 0.30), scale=1.5, detail=14, rough=(0.8, 1.0), bump=0.5)
    elif name == "ground":
        _noise_mix(tree, bsdf, (0.33, 0.28, 0.18), (0.20, 0.25, 0.11), scale=0.03, detail=12, rough=(0.85, 1.0), bump=0.2)
    elif name == "grass":
        _noise_mix(tree, bsdf, (0.13, 0.22, 0.07), (0.22, 0.30, 0.10), scale=0.2, detail=10, rough=(0.8, 1.0), bump=0.3)
    elif name == "sand":
        _noise_mix(tree, bsdf, (0.72, 0.63, 0.47), (0.80, 0.72, 0.56), scale=0.3, rough=(0.85, 1.0), bump=0.2)
    elif name in ("asphalt", "asphalt_road"):
        _noise_mix(tree, bsdf, (0.07, 0.07, 0.075), (0.13, 0.13, 0.135), scale=2, detail=12, rough=(0.75, 0.95), bump=0.2)
    elif name == "paving":
        # pavement slabs, 0.6 x 0.4 m, light and worn, with dark joints
        n, ln = tree.nodes, tree.links
        tc = n.new("ShaderNodeTexCoord")
        br = n.new("ShaderNodeTexBrick")
        br.inputs["Scale"].default_value = 1.0
        br.inputs["Brick Width"].default_value = 0.6
        br.inputs["Row Height"].default_value = 0.4
        br.inputs["Mortar Size"].default_value = 0.008
        br.inputs["Color1"].default_value = (0.50, 0.48, 0.44, 1)
        br.inputs["Color2"].default_value = (0.43, 0.41, 0.37, 1)
        br.inputs["Mortar"].default_value = (0.22, 0.21, 0.19, 1)
        ln.new(tc.outputs["Object"], br.inputs["Vector"])
        ln.new(_macro(tree, tc, br.outputs["Color"], 0.8, 1.1, 10.0), bsdf.inputs["Base Color"])
        bsdf.inputs["Roughness"].default_value = 0.85
    elif name == "rail":
        _noise_mix(tree, bsdf, (0.20, 0.17, 0.14), (0.28, 0.25, 0.22), scale=3, rough=(0.8, 1.0))
    elif name == "water":
        # deep Mediterranean blue, as Google's own sea photographs: a dark body, a soft sheen
        bsdf.inputs["Base Color"].default_value = (0.010, 0.040, 0.070, 1)
        bsdf.inputs["Roughness"].default_value = 0.3
        bsdf.inputs["Specular IOR Level"].default_value = 0.12
        n = tree.nodes
        tc = n.new("ShaderNodeTexCoord")
        wave = n.new("ShaderNodeTexNoise")
        wave.inputs["Scale"].default_value = 0.35
        wave.inputs["Detail"].default_value = 6
        tree.links.new(tc.outputs["Object"], wave.inputs["Vector"])
        b = n.new("ShaderNodeBump")
        b.inputs["Strength"].default_value = 0.08
        tree.links.new(wave.outputs["Fac"], b.inputs["Height"])
        tree.links.new(b.outputs["Normal"], bsdf.inputs["Normal"])
    elif name == "sea_clear":
        _sea(tree, bsdf)
    elif name == "sea_bed":
        _noise_mix(tree, bsdf, (0.03, 0.05, 0.05), (0.06, 0.08, 0.07), scale=0.2, rough=(0.9, 1.0), bump=0.0)
    elif name == "facade_real":
        _facade_real(tree, bsdf)
    elif name == "road_paint":
        bsdf.inputs["Base Color"].default_value = (0.82, 0.82, 0.78, 1)
        bsdf.inputs["Roughness"].default_value = 0.7
    elif name == "road_worn":
        # sun-bleached asphalt, as roads look from the air on a dry coast
        _noise_mix(tree, bsdf, (0.085, 0.087, 0.09), (0.14, 0.142, 0.145), scale=1.0, detail=10, rough=(0.75, 0.95), bump=0.15)
    elif name in ("armour_a", "armour_b", "armour_top"):
        # a rock mound drawn as TritoMoor draws one: two tones of armour stone in blocks along
        # its slopes and a lighter crest, quiet enough that the shape reads before the stone
        base = {"armour_a": (0.212, 0.195, 0.155), "armour_b": (0.144, 0.130, 0.102),
                "armour_top": (0.270, 0.251, 0.205)}[name]
        _noise_mix(tree, bsdf, tuple(c * 0.85 for c in base), tuple(min(1.0, c * 1.15) for c in base),
                   scale=1.6, detail=4, rough=(0.85, 1.0), bump=0.35)
        _boulders(tree, bsdf)
    elif name == "armour":
        # limestone armour stone: pale grey-beige, each face a little different, rough
        _noise_mix(tree, bsdf, (0.24, 0.22, 0.19), (0.50, 0.47, 0.41), scale=0.9, detail=6, rough=(0.8, 1.0), bump=0.6)
    elif name == "land":
        # dry Levantine fields and bare ground, as the photograph shows them: dusty tan
        _noise_mix(tree, bsdf, (0.27, 0.20, 0.12), (0.38, 0.30, 0.19), scale=0.06, detail=10, rough=(0.85, 1.0), bump=0.25)
    elif name == "tree_crown":
        # olive, carob and citrus crowns from the air: deep green with lighter tops
        _noise_mix(tree, bsdf, (0.035, 0.06, 0.02), (0.10, 0.15, 0.05), scale=0.8, detail=6, rough=(0.75, 0.95), bump=0.6)
    elif name == "land_green":
        # tree crowns, orchards and irrigated fields seen from above: deep olive green
        _noise_mix(tree, bsdf, (0.045, 0.075, 0.025), (0.11, 0.15, 0.055), scale=0.35, detail=8, rough=(0.8, 1.0), bump=0.5)
    elif name == "land_paved":
        # asphalt, concrete yards and hard standing: neutral grey, worn in patches
        # (warm, as sun-bleached concrete and dusty asphalt are: a neutral grey reads as water
        # under the blue sky light from this low view)
        _noise_mix(tree, bsdf, (0.15, 0.13, 0.10), (0.23, 0.21, 0.17), scale=0.08, detail=8, rough=(0.75, 0.95), bump=0.1)
    elif name == "greenhouse":
        # white plastic sheeting over light frames
        _noise_mix(tree, bsdf, (0.70, 0.72, 0.72), (0.82, 0.84, 0.84), scale=0.5, rough=(0.35, 0.6), bump=0.05)
    elif name == "wake":
        # churned water behind a boat: white foam broken by the sea showing through
        n, ln = tree.nodes, tree.links
        bsdf.inputs["Base Color"].default_value = (0.80, 0.84, 0.85, 1)
        bsdf.inputs["Roughness"].default_value = 0.6
        tc = n.new("ShaderNodeTexCoord")
        bits = n.new("ShaderNodeTexNoise")
        bits.inputs["Scale"].default_value = 0.6
        bits.inputs["Detail"].default_value = 8.0
        ln.new(tc.outputs["Object"], bits.inputs["Vector"])
        cut = n.new("ShaderNodeMapRange")
        cut.inputs["From Min"].default_value = 0.5
        cut.inputs["From Max"].default_value = 0.66
        ln.new(bits.outputs["Fac"], cut.inputs["Value"])
        # fading out toward the far end of the wake (object x runs back from the stern)
        sep = n.new("ShaderNodeSeparateXYZ")
        ln.new(tc.outputs["Object"], sep.inputs["Vector"])
        fade = n.new("ShaderNodeMapRange")
        fade.inputs["From Min"].default_value = -32.0
        fade.inputs["From Max"].default_value = -5.0
        ln.new(sep.outputs["X"], fade.inputs["Value"])
        both = n.new("ShaderNodeMath")
        both.operation = "MULTIPLY"
        ln.new(cut.outputs["Result"], both.inputs[0])
        ln.new(fade.outputs["Result"], both.inputs[1])
        out = next(nd for nd in n if nd.type == "OUTPUT_MATERIAL")
        clear = n.new("ShaderNodeBsdfTransparent")
        mix = n.new("ShaderNodeMixShader")
        ln.new(both.outputs["Value"], mix.inputs["Fac"])
        ln.new(clear.outputs["BSDF"], mix.inputs[1])
        ln.new(bsdf.outputs["BSDF"], mix.inputs[2])
        ln.new(mix.outputs["Shader"], out.inputs["Surface"])
    elif name == "solar":
        # solar water heater panels: dark blue-black glass in an aluminium frame
        bsdf.inputs["Base Color"].default_value = (0.02, 0.03, 0.05, 1)
        bsdf.inputs["Roughness"].default_value = 0.15
        bsdf.inputs["Specular IOR Level"].default_value = 0.6
    elif name == "tank":
        # white-painted steel tanks
        _noise_mix(tree, bsdf, (0.72, 0.72, 0.70), (0.80, 0.80, 0.78), scale=0.4, rough=(0.4, 0.6), bump=0.02)
    elif name == "facade":              # the neighbours: rendered plaster and stone
        _noise_mix(tree, bsdf, (0.62, 0.58, 0.52), (0.78, 0.75, 0.70), scale=0.08, rough=(0.7, 0.9), bump=0.1)
    elif name == "facade_dark":
        _noise_mix(tree, bsdf, (0.35, 0.36, 0.38), (0.48, 0.49, 0.50), scale=0.08, rough=(0.5, 0.8), bump=0.1)
    elif name == "roof":
        _noise_mix(tree, bsdf, (0.40, 0.39, 0.37), (0.55, 0.53, 0.50), scale=0.3, rough=(0.8, 1.0), bump=0.2)
    elif name == "crane_yellow":
        _noise_mix(tree, bsdf, (0.85, 0.55, 0.02), (0.92, 0.65, 0.06), scale=10, rough=(0.35, 0.55), bump=0.03)
    elif name == "plant_yellow":
        _noise_mix(tree, bsdf, (0.80, 0.50, 0.03), (0.88, 0.60, 0.08), scale=10, rough=(0.3, 0.5), bump=0.03)
    elif name == "truck_white":
        bsdf.inputs["Base Color"].default_value = (0.85, 0.85, 0.83, 1)
        bsdf.inputs["Roughness"].default_value = 0.25
    elif name == "drum_orange":
        bsdf.inputs["Base Color"].default_value = (0.85, 0.32, 0.05, 1)
        bsdf.inputs["Roughness"].default_value = 0.35
    elif name == "rubber":
        bsdf.inputs["Base Color"].default_value = (0.02, 0.02, 0.02, 1)
        bsdf.inputs["Roughness"].default_value = 0.8
    elif name == "dark_metal":
        bsdf.inputs["Base Color"].default_value = (0.08, 0.08, 0.09, 1)
        bsdf.inputs["Metallic"].default_value = 0.7
        bsdf.inputs["Roughness"].default_value = 0.5
    elif name == "cab_glass":
        bsdf.inputs["Base Color"].default_value = (0.05, 0.07, 0.08, 1)
        bsdf.inputs["Roughness"].default_value = 0.05
    elif name == "hivis":
        bsdf.inputs["Base Color"].default_value = (1.0, 0.35, 0.0, 1)
        bsdf.inputs["Roughness"].default_value = 0.6
    elif name == "hivis_yellow":
        bsdf.inputs["Base Color"].default_value = (0.85, 0.95, 0.05, 1)
        bsdf.inputs["Roughness"].default_value = 0.6
    elif name == "workwear":
        bsdf.inputs["Base Color"].default_value = (0.06, 0.08, 0.13, 1)
        bsdf.inputs["Roughness"].default_value = 0.9
    elif name == "skin":
        bsdf.inputs["Base Color"].default_value = (0.55, 0.38, 0.27, 1)
        bsdf.inputs["Roughness"].default_value = 0.6
        bsdf.inputs["Subsurface Weight"].default_value = 0.1
    elif name == "helmet":
        bsdf.inputs["Base Color"].default_value = (0.92, 0.92, 0.9, 1)
        bsdf.inputs["Roughness"].default_value = 0.3
    elif name == "hoarding":
        # painted steel site hoarding, dark green and weathered (not a toy blue)
        _noise_mix(tree, bsdf, (0.07, 0.13, 0.10), (0.13, 0.19, 0.15), scale=2.5, rough=(0.55, 0.8), bump=0.08)
    elif name == "cabin":
        _noise_mix(tree, bsdf, (0.85, 0.85, 0.82), (0.92, 0.92, 0.9), scale=4, rough=(0.4, 0.6), bump=0.03)
    elif name == "formwork":
        _noise_mix(tree, bsdf, (0.55, 0.36, 0.12), (0.65, 0.45, 0.18), scale=6, rough=(0.5, 0.7), bump=0.03)
    elif name == "rebar":
        bsdf.inputs["Base Color"].default_value = (0.25, 0.12, 0.07, 1)
        bsdf.inputs["Metallic"].default_value = 0.6
        bsdf.inputs["Roughness"].default_value = 0.7
    else:
        bsdf.inputs["Base Color"].default_value = (0.6, 0.6, 0.6, 1)
    if name in ("land", "land_green", "land_paved", "armour_a", "armour_b", "armour_top", "road_worn", "grass", "sand"):
        # open ground seen low from far off: no sky sheen (at a glancing view even rough
        # ground mirrors the pale sky and the land turns a washed-out blue-white)
        bsdf.inputs["Specular IOR Level"].default_value = 0.08
    if name in JOINTED:
        _joints(tree, bsdf)
    if SEA_Z is not None and name in WATERLINE:
        _waterline(tree, bsdf, SEA_Z)
    _cache[name] = m
    return m


def imagery(path: str, name: str = "st_imagery"):
    """The aerial photo draped over the terrain, slightly rough so it does not shine."""
    import bpy
    if name in _cache:
        return _cache[name]
    m, bsdf, tree = _principled(name)
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(path)
    tex.extension = "EXTEND"
    tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.9
    bsdf.inputs["Specular IOR Level"].default_value = 0.2
    _cache[name] = m
    return m


# The role each IFC class plays.
FOR_KIND = {
    "IFCPILE": "concrete_fresh", "IFCFOOTING": "concrete_fresh", "IFCCOLUMN": "concrete",
    "IFCWALL": "concrete", "IFCWALLSTANDARDCASE": "concrete", "IFCSLAB": "concrete",
    "IFCBEAM": "concrete", "IFCMEMBER": "steel", "IFCPLATE": "steel", "IFCSTAIR": "concrete",
    "IFCSTAIRFLIGHT": "concrete", "IFCRAMP": "concrete", "IFCRAMPFLIGHT": "concrete",
    "IFCROOF": "roof", "IFCCURTAINWALL": "glass", "IFCWINDOW": "glass", "IFCDOOR": "wood",
    "IFCRAILING": "mullion", "IFCCOVERING": "facade",
}


def for_element(kind: str):
    return get(FOR_KIND.get(kind, "steel" if "FLOW" in kind or "SEGMENT" in kind else "concrete"))


def reset() -> None:
    global SEA_Z
    _cache.clear()
    SEA_Z = None


#: The sea's level in the scene (set by a marine build): stone, piles and walls standing in it get
#: a waterline: dark wet stone a little above it, a broken white wash right at it.
SEA_Z: float | None = None
WATERLINE = ("armour", "armour_a", "armour_b", "armour_top", "rock", "concrete_old", "concrete_fresh", "concrete")


def _waterline(tree, bsdf, sea: float) -> None:
    """Where water meets stone or concrete it is never a clean cut: the stone is darker and glossy
    with wet up to about half a metre, and the swell breaks into a broken white wash along it."""
    n, ln = tree.nodes, tree.links
    sock = bsdf.inputs["Base Color"]
    if not sock.links:
        return
    colour = sock.links[0].from_socket
    geo = n.new("ShaderNodeNewGeometry")
    sep = n.new("ShaderNodeSeparateXYZ")
    ln.new(geo.outputs["Position"], sep.inputs["Vector"])
    # ragged edges: the line rises and falls with the waves along it
    rag = n.new("ShaderNodeTexNoise")
    rag.inputs["Scale"].default_value = 0.45
    rag.inputs["Detail"].default_value = 6.0
    ln.new(geo.outputs["Position"], rag.inputs["Vector"])
    lift = n.new("ShaderNodeMath")
    lift.operation = "MULTIPLY_ADD"
    lift.inputs[1].default_value = 0.6
    lift.inputs[2].default_value = -0.3
    ln.new(rag.outputs["Fac"], lift.inputs[0])
    h = n.new("ShaderNodeMath")
    h.operation = "SUBTRACT"
    ln.new(sep.outputs["Z"], h.inputs[0])
    ln.new(lift.outputs["Value"], h.inputs[1])
    off = n.new("ShaderNodeMath")
    off.operation = "SUBTRACT"
    off.inputs[1].default_value = sea
    ln.new(h.outputs["Value"], off.inputs[0])
    wet = n.new("ShaderNodeMapRange")              # 1 at and below the water, 0 by 0.7 m above it
    wet.inputs["From Min"].default_value = 0.7
    wet.inputs["From Max"].default_value = 0.05
    ln.new(off.outputs["Value"], wet.inputs["Value"])
    dark = n.new("ShaderNodeMix")
    dark.data_type = "RGBA"
    dark.blend_type = "MULTIPLY"
    dark.inputs["B"].default_value = (0.45, 0.47, 0.46, 1)
    ln.new(wet.outputs["Result"], dark.inputs["Factor"])
    ln.new(colour, dark.inputs["A"])
    # the wash: a thin broken band at the water's edge
    band = n.new("ShaderNodeMath")
    band.operation = "ABSOLUTE"
    ln.new(off.outputs["Value"], band.inputs[0])
    near = n.new("ShaderNodeMapRange")
    near.inputs["From Min"].default_value = 0.28
    near.inputs["From Max"].default_value = 0.0
    ln.new(band.outputs["Value"], near.inputs["Value"])
    bits = n.new("ShaderNodeTexNoise")
    bits.inputs["Scale"].default_value = 2.2
    bits.inputs["Detail"].default_value = 8.0
    ln.new(geo.outputs["Position"], bits.inputs["Vector"])
    broken = n.new("ShaderNodeMapRange")
    broken.inputs["From Min"].default_value = 0.45
    broken.inputs["From Max"].default_value = 0.62
    ln.new(bits.outputs["Fac"], broken.inputs["Value"])
    foam = n.new("ShaderNodeMath")
    foam.operation = "MULTIPLY"
    ln.new(near.outputs["Result"], foam.inputs[0])
    ln.new(broken.outputs["Result"], foam.inputs[1])
    white = n.new("ShaderNodeMix")
    white.data_type = "RGBA"
    white.inputs["B"].default_value = (0.78, 0.80, 0.80, 1)
    ln.new(foam.outputs["Value"], white.inputs["Factor"])
    ln.new(dark.outputs["Result"], white.inputs["A"])
    ln.new(white.outputs["Result"], sock)
    # wet is glossy
    rs = bsdf.inputs["Roughness"]
    if rs.links:
        rough = rs.links[0].from_socket
        gloss = n.new("ShaderNodeMix")
        gloss.data_type = "FLOAT"
        gloss.inputs["B"].default_value = 0.35
        ln.new(wet.outputs["Result"], gloss.inputs["Factor"])
        ln.new(rough, gloss.inputs["A"])
        ln.new(gloss.outputs["Result"], rs)

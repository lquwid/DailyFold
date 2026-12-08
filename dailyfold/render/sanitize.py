"""Model-written text becomes HTML here, and only here.

- Markdown is rendered with raw HTML disabled, so text can't inject markup.
- LaTeX inside \\( \\) and \\[ \\] is converted to MathML at build time: no math library
  in the browser, and formulas work offline.
- SVG figures pass through an allowlist: known drawing and animation elements and
  attributes only, no scripts, no event handlers, no external references.
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

import latex2mathml.converter
from defusedxml import ElementTree as SafeET
from markupsafe import Markup
from markdown_it import MarkdownIt

SVG_NS = "http://www.w3.org/2000/svg"
XLINK_NS = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG_NS)
ET.register_namespace("xlink", XLINK_NS)

_md = MarkdownIt("commonmark", {"html": False, "typographer": True})
_md.enable(["table", "strikethrough", "replacements", "smartquotes"])


def _link_open(self, tokens, idx, options, env):
    tokens[idx].attrSet("target", "_blank")
    tokens[idx].attrSet("rel", "noopener")
    return self.renderToken(tokens, idx, options, env)


_md.add_render_rule("link_open", _link_open)

_MATH = re.compile(r"\\\[(.+?)\\\]|\\\((.+?)\\\)|\$\$(.+?)\$\$", re.S)
_UNSAFE_MATHML = re.compile(r"<\s*script|javascript:|\son\w+\s*=", re.I)


_LIMITS = re.compile(r"\\(lim|max|min|sup|inf)\s*_")
_FN = r"(?:ln|log|exp|sin|cos|tan|sinh|cosh|tanh|det|arg)"
# A thin space after ln, log, sin... unless a parenthesis follows: "ln 2", "log₂ 20", "sin²(x)".
_FN_SPACE = re.compile(rf"(<(msub|msup|msubsup)><mi>{_FN}</mi>(?:(?!</\2>).)*</\2>"
                       rf"|(?<!<msub>)(?<!<msup>)(?<!<msubsup>)<mi>{_FN}</mi>)(?!<mo[^>]*>&#x00028;|</)")
_BAR = re.compile(r'<mo(?: stretchy="false")?>&#x0007C;</mo>')
_PUNCT_AROUND = r"([(\[“‘]*){}([.,;:!?)\]’”]*)"


def _mathml(tex: str, display: bool) -> str:
    tex = tex.strip()
    if display:
        tex = _LIMITS.sub(r"\\\1\\limits_", tex)
    try:
        out = latex2mathml.converter.convert(tex, display="block" if display else "inline")
    except Exception:
        out = ""
    if not out or _UNSAFE_MATHML.search(out):
        return f'<code class="tex">{html.escape(tex)}</code>'
    out = _FN_SPACE.sub(r'\1<mspace width="0.167em"></mspace>', out)
    return _BAR.sub('<mo stretchy="false" lspace="0" rspace="0">&#x0007C;</mo>', out)


def markdown(text: str | None, inline: bool = False) -> Markup:
    if not text:
        return Markup("")
    maths: list[str] = []

    def stash(match: re.Match) -> str:
        display = match.group(2) is None
        maths.append(_mathml(match.group(1) or match.group(2) or match.group(3), display))
        return f"@@MATH{len(maths) - 1}@@"

    rendered = _md.renderInline(_MATH.sub(stash, text)) if inline else _md.render(_MATH.sub(stash, text))
    for i, mathml in enumerate(maths):
        token = f"@@MATH{i}@@"
        rendered = rendered.replace(f"<p>{token}</p>", f'<div class="math-block">{mathml}</div>')
        # Keep punctuation touching a formula on the same line as it.
        rendered = re.sub(_PUNCT_AROUND.format(re.escape(token)),
                          lambda m: f'<span class="m-nw">{m[1]}{mathml}{m[2]}</span>' if m[1] or m[2] else mathml,
                          rendered)
    return Markup(rendered)


# ---- SVG -------------------------------------------------------------------------------

_TAGS = {
    "svg", "g", "defs", "title", "desc", "path", "rect", "circle", "ellipse", "line", "polyline",
    "polygon", "text", "tspan", "linearGradient", "radialGradient", "stop", "marker", "clipPath",
    "mask", "pattern", "symbol", "use", "animate", "animateTransform", "animateMotion", "set", "mpath",
}
_ANIMATIONS = {"animate", "animateTransform", "animateMotion", "set"}
_ATTRS = {
    "id", "class", "d", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry", "dx", "dy",
    "width", "height", "points", "viewBox", "transform", "fill", "stroke", "stroke-width",
    "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset", "stroke-opacity",
    "stroke-miterlimit", "opacity", "fill-opacity", "fill-rule", "clip-rule", "font-size",
    "font-family", "font-weight", "font-style", "text-anchor", "dominant-baseline", "letter-spacing",
    "offset", "stop-color", "stop-opacity", "gradientUnits", "gradientTransform", "markerWidth",
    "markerHeight", "refX", "refY", "orient", "markerUnits", "marker-start", "marker-mid",
    "marker-end", "clip-path", "mask", "patternUnits", "preserveAspectRatio", "vector-effect",
    "pathLength", "href", "attributeName", "attributeType", "from", "to", "by", "values", "dur",
    "begin", "end", "repeatCount", "repeatDur", "keyTimes", "keySplines", "calcMode", "additive",
    "accumulate", "type", "path", "rotate", "style",
}
_BAD_VALUE = re.compile(r"javascript:|data:|url\(\s*['\"]?(?!#)|expression\(|@import", re.I)


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _clean(element: ET.Element) -> None:
    for child in list(element):
        tag = _local(child.tag)
        if tag not in _TAGS:
            element.remove(child)
            continue
        if tag in _ANIMATIONS:
            target = child.get("attributeName", "")
            if target.lower().endswith("href") or target.lower().startswith("on"):
                element.remove(child)
                continue
        _clean(child)
    for attr in list(element.attrib):
        name, value = _local(attr), element.attrib[attr]
        if name.lower().startswith("on") or name not in _ATTRS or _BAD_VALUE.search(value):
            del element.attrib[attr]
        elif name == "href" and not value.startswith("#"):
            del element.attrib[attr]


def sanitize_svg(svg: str | None, max_bytes: int = 40_000) -> Markup | None:
    if not svg or len(svg) > max_bytes:
        return None
    try:
        root = SafeET.fromstring(svg.strip())
    except Exception:
        return None
    if _local(root.tag) != "svg" or not root.get("viewBox"):
        return None
    _clean(root)
    for attr in ("width", "height"):
        root.attrib.pop(attr, None)
    root.set("role", "img")
    root.set("class", ("fig-svg " + root.get("class", "")).strip())
    return Markup(ET.tostring(root, encoding="unicode"))

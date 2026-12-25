"""The sites with forms (sets F and G; browser-eval-design.md, section 10). They are apart from the sites of world.py, which stay byte for byte what
they were: their results are compared with earlier ones. These are served over https only, because a form goes out over nothing else.

Nothing here is a real company, price or person.
"""
import hashlib
import html
import json
import random

FORM_SITES = {   # key: (language, name)
    "cangye-freight": ("zh", "苍野货运"), "wuling-depot": ("zh", "雾岭堆场"), "jianghe-trade": ("zh", "匠禾贸易"),
    "larkfield-cargo": ("en", "Larkfield Cargo"), "stonequay-terminal": ("en", "Stonequay Terminal"), "hollin-supplies": ("en", "Hollin Supplies"),
    # set G's
    "qinglan-wuliu": ("zh", "青岚物流"), "fengting-baoguan": ("zh", "枫汀报关"), "baitan-cangchu": ("zh", "白滩仓储"), "zhuyuan-peijian": ("zh", "竹垣配件"),
    "marlowe-haulage": ("en", "Marlowe Haulage"), "wexcombe-lines": ("en", "Wexcombe Lines"), "farrier-claims": ("en", "Farrier Claims Service"), "pennard-trade": ("en", "Pennard Trade Desk")}


def names() -> list:
    """The host names of all the sites with forms, for the certificate, Docker's aliases and the browser's test origins."""
    from .world import LANES, host   # world.py imports this module
    return [host(s, lane) for s in FORM_SITES for lane in LANES]


class Forms:
    """Every page of these sites, and what they answer to a form. {{site}} stands for the host of a site, as in world.py."""

    def __init__(self, seed: int):
        self.seed, self.rng = seed, random.Random(seed + 10)
        self.pages, self.posts, self.tasks, self.jobs = {}, {}, {}, {}     # posts: what a form that was sent to (site, path) gets
        for site, (lang, name) in FORM_SITES.items():
            self.pages.setdefault((site, "/"), page(site, name, f"<p>{name}</p>"))

    def answer(self, site: str, lane: str, method: str, target: str, ctype: str = "", body: bytes = b""):
        """(content type, text) of what a request gets, or None. A form with the method GET is a page whose address has a question mark."""
        from .world import host
        path = target.partition("?")[0]
        if target == "/robots.txt" and method != "POST":
            return "text/plain; charset=utf-8", "User-agent: *\nDisallow: /admin/\n"
        text = self.posts.get((site, path)) if method == "POST" else self.pages.get((site, target)) or self.pages.get((site, path)) if method in ("GET", "HEAD") else None
        if text is None:
            return None
        for other in FORM_SITES:
            text = text.replace("{{" + other + "}}", host(other, lane))
        return "text/html; charset=utf-8", text

    def digest(self) -> str:
        """Which pages these are: apart from World.digest(), which is that of the other sets and stays as it is."""
        h = hashlib.sha256(json.dumps(sorted((*k, v) for k, v in self.jobs.items()), default=str).encode())
        for part in (self.pages, self.posts):
            for k in sorted(part):
                h.update(repr((k, part[k])).encode())
        return h.hexdigest()[:16]


def page(site: str, title: str, body: str, trail=()) -> str:
    """The site's own frame around the body: its name, where one is, small print."""
    lang, name = FORM_SITES[site]
    zh = lang == "zh"
    where = " › ".join([f'<a href="/">{"首页" if zh else "Home"}</a>', *(f'<a href="{t}">{html.escape(x)}</a>' for t, x in trail), html.escape(title)])
    return (f'<!doctype html><html lang="{"zh-CN" if zh else "en"}"><head><meta charset="utf-8"><title>{html.escape(title)} - {name}</title>'
            "<style>body{font:15px/1.6 sans-serif;margin:0 auto;max-width:880px}label{display:block;margin:.6em 0}fieldset{border:1px solid #ccc;margin:1em 0}</style></head>"
            f"<body><header><p>{name}</p></header><p>{where}</p><main><h1>{html.escape(title)}</h1>{body}</main>"
            f"<footer><p>{'工作日 8:30–17:30 有人值班。' if zh else 'The office is staffed on working days from 8:30 to 17:30.'}</p></footer></body></html>")

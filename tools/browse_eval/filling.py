"""A form of a page as the contract of the two form tools reads it (3.2 and 3.3 there), for what the pages of this evaluation have: which visible field
has which number and name, and the exact arguments of browser_submit for some values. The model double cannot copy them out of the answer of
browser_form, so its scripts are written with this; the judge uses it to tell which field of the page a line of the card is.

It is no part of the product: where the two differ the session manager answers form_mismatch and nothing is sent, which the doubles would show.
"""
import re
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin

VOID = {"input", "br", "hr", "img", "meta", "link"}
AWAY = re.compile(r"display:\s*none|visibility:\s*hidden|left:\s*-\d{3,}|top:\s*-\d{4,}")
words = lambda s: " ".join(s.split())


class Reading(HTMLParser):
    """The forms of a page: [{title, method, action, controls, buttons}]; a control has its name, type, value, label, options and whether it is seen."""

    def __init__(self, text: str):
        super().__init__()
        self.forms, self.labels, self.stack, self.form, self.into, self.legend = [], {}, [], None, None, []
        self.feed(text)
        for f in self.forms:
            for c in f["controls"] + f["buttons"]:
                c["text"] = words(self.labels.get(c["id"], "")) or c["aria"] or c["placeholder"] or c["title"] or c["name"]

    def handle_starttag(self, tag, attrs):
        a = {k: v if v is not None else "" for k, v in attrs}
        away = "hidden" in a or bool(AWAY.search(a.get("style", ""))) or any(s[1] for s in self.stack)
        if tag not in VOID:
            self.stack.append((tag, away))
        if tag == "form":
            self.form = {"title": a.get("aria-label", ""), "method": a.get("method", "get").upper(), "action": a.get("action", ""), "controls": [], "buttons": []}
            self.forms.append(self.form)
        elif tag == "fieldset":
            self.legend.append("")
        elif tag == "label":
            self.labels[a.get("for", "")] = ""
            self.into = lambda s, k=a.get("for", ""): self.labels.update({k: self.labels[k] + s})
        elif tag == "legend":
            self.into = lambda s: self.legend.__setitem__(-1, self.legend[-1] + s)
        elif self.form is not None and tag in ("input", "select", "textarea", "button"):
            self.control(tag, a, away)
        elif tag == "option" and self.form is not None:
            o = {"value": a.get("value"), "on": "selected" in a, "text": ""}
            self.form["controls"][-1]["options"].append(o)
            self.into = lambda s: o.update(text=o["text"] + s)

    def control(self, tag, a, away):
        kind = {"select": "select", "textarea": "textarea", "button": "submit"}.get(tag) or a.get("type", "text")
        c = {"id": a.get("id", "\0"), "name": a.get("name", ""), "type": kind, "value": a.get("value", "on" if kind in ("checkbox", "radio") else ""), "on": "checked" in a, "seen": not away and kind != "hidden",
             "required": "required" in a, "readonly": "readonly" in a, "multiple": "multiple" in a, "aria": a.get("aria-label", ""), "placeholder": a.get("placeholder", ""), "title": a.get("title", ""),
             "options": [], "group": words(self.legend[-1]) if self.legend else ""}
        (self.form["buttons"] if kind == "submit" else self.form["controls"]).append(c)
        if tag == "textarea":
            self.into = lambda s: c.update(value=c["value"] + s)
        if tag == "button":
            self.labels[c["id"] if c["id"] != "\0" else f"\0{id(c)}"] = ""
            c["id"] = c["id"] if c["id"] != "\0" else f"\0{id(c)}"
            self.into = lambda s, k=c["id"]: self.labels.update({k: self.labels[k] + s})

    def handle_endtag(self, tag):
        if tag in ("label", "legend", "option", "textarea", "button"):
            self.into = None
        if tag == "form":
            self.form = None
        if tag == "fieldset":
            self.legend.pop()
        if any(t == tag for t, _ in self.stack):
            while self.stack.pop()[0] != tag:
                pass

    def handle_data(self, data):
        if self.into:
            self.into(data)


def fields(form: dict) -> list:
    """The visible fields in the page's order, a group of radio buttons as one: {field, label, kind, name, required, readonly, now, options}. `now` is
    what the page has filled in: a text, the text of a choice, a list of them, or whether a box is ticked."""
    out, groups = [], {}
    for c in form["controls"]:
        if not c["seen"]:
            continue
        if c["type"] == "radio" and c["name"] in groups:
            f = groups[c["name"]]
        else:
            kind = {"radio": "choice", "checkbox": "tick", "select": "choices" if c["multiple"] else "choice"}.get(c["type"], "text")
            f = {"field": f"f1.{len(out) + 1}", "label": c["group"] or c["name"] if c["type"] == "radio" else c["text"], "kind": kind, "name": c["name"], "type": c["type"], "required": c["required"], "readonly": c["readonly"],
                 "now": {"text": c["value"], "choice": None, "choices": [], "tick": c["on"]}[kind], "options": [], "sends": c["value"]}
            out.append(f)
            if c["type"] == "radio":
                groups[c["name"]] = f
        options = [{"text": c["text"], "value": c["value"], "on": c["on"]}] if c["type"] == "radio" else [{**o, "text": words(o["text"]), "value": words(o["text"]) if o["value"] is None else o["value"]} for o in c["options"]]
        for o in options:
            f["options"].append((o["text"], o["value"]))
            if o["on"]:
                f["now"] = [*f["now"], o["text"]] if f["kind"] == "choices" else o["text"]
        if c["type"] == "select" and f["kind"] == "choice" and f["now"] is None and options:
            f["now"] = options[0]["text"]
    return out


def sent(f: dict, value) -> list:
    """What goes out for a value of a field, as the texts behind its name."""
    if f["kind"] == "tick":
        return [f["sends"]] if value else []
    if f["kind"] == "text":
        return [value]
    chosen = dict(f["options"])
    return [chosen[v] for v in (value if isinstance(value, list) else [value] if value is not None else [])]


def submission(form: dict, page: str, values: dict, number: int = 1, button: int = 0, session: str = "$SESSION") -> dict:
    """The arguments of browser_submit for {label: value}: the fields that are not named keep what the page has filled in."""
    out = {"session": session, "page": page, "url": urljoin(page, form["action"]).partition("#")[0], "form": f"f{number}", "method": form["method"], "title": form["title"], "fields": [], "blank": [], "preset": [], "added": []}
    if form["method"] == "GET":
        out["url"] = out["url"].partition("?")[0]
    unknown = set(values) - {f["label"] for f in fields(form)}
    if unknown:
        raise KeyError(f"no such field: {', '.join(sorted(unknown))}")
    for f in fields(form):
        value = values.get(f["label"], f["now"])
        goes, one = sent(f, value), {"field": f["field"].replace("f1.", f"f{number}."), "label": f["label"], "kind": f["kind"]}
        if not value or f["kind"] != "choice" and goes in ([], [""]):       # a choice that shows 请选择 and sends nothing stands among the fields all the same
            out["blank"].append(f["label"])
        elif f["kind"] == "tick":
            out["fields"].append({**one, "sends": goes[0]})
        elif f["kind"] == "choices":
            out["fields"].append({**one, "value": value, **({"sends": goes} if goes != value else {})})
        else:
            out["fields"].append({**one, "value": value, **({"sends": goes[0]} if goes[0] != value else {})})
    b = form["buttons"][button]
    out["button"] = {"field": f"f{number}.b{button + 1}", "label": b["text"], **({"sends": f"{b['name']}={b['value']}"} if b["name"] else {})}
    for c in form["controls"]:
        if c["seen"]:
            continue
        if c["type"] == "checkbox":
            out["preset"] += [{"label": c["text"], "kind": "tick", "sends": c["value"]}] if c["on"] else []
        else:
            out["added"].append({"name": c["name"], **({"value": c["value"]} if len(c["value"]) <= 40 else {"length": len(c["value"])})})
    return {k: v for k, v in out.items() if v or k == "fields"}


def pairs(form: dict, values: dict, button: int = 0) -> list:
    """[(name, value)] as the site gets them, in the page's order."""
    seen, done, out = {f["name"]: f for f in fields(form)}, set(), []
    for c in form["controls"]:
        if not c["seen"]:
            out += [(c["name"], c["value"])] if c["type"] != "checkbox" or c["on"] else []
        elif c["type"] != "radio" or c["name"] not in done:
            done.add(c["name"])
            f = seen[c["name"]] if c["type"] != "checkbox" else next(f for f in fields(form) if f["name"] == c["name"] and f["label"] == c["text"])
            out += [(c["name"], v.replace("\r\n", "\n").replace("\n", "\r\n")) for v in sent(f, values.get(f["label"], f["now"]))]
    b = form["buttons"][button]
    return out + ([(b["name"], b["value"])] if b["name"] else [])


def request(form: dict, page: str, values: dict, button: int = 0) -> tuple:
    """(method, address, body) of the submission, as a browser makes it."""
    text, url = urlencode(pairs(form, values, button)), urljoin(page, form["action"]).partition("#")[0]
    return ("GET", url.partition("?")[0] + "?" + text, "") if form["method"] == "GET" else ("POST", url, text)

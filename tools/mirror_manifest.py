"""A downloaded release manifest with its images named as this platform's mirror names them (releases/mirror-images.yaml):

  python3 -I tools/mirror_manifest.py < upstream.yaml > mirrored.yaml

A release manifest names the upstream images. The kind scripts load the mirror's into the nodes, so a node that cannot pull waits for ever
for an image it holds under another name, and one that can pull goes past the mirror. The mapping is tools/mirror_images.py's: no table here.

Looked at, in every document: `image` and `imageName`; an environment variable, a container argument (--x-image=REF, --x-image REF) or a key of a
ConfigMap or Secret (decoded) whose name says it is an image: the whole value is one. In every other string: whatever reads as
registry/path:tag or registry/path@digest. The descriptions in a CustomResourceDefinition are prose and are left.

Exit 1, with nothing on standard output, when an image is not in the list, is pinned to another digest than the listed one, or cannot be read:
a name that was not rewritten never passes silently. An already rewritten manifest comes out the same. What was done is said on standard error.

UNUSED: arguments with an image that is not mirrored because this platform never runs it. It gets the name the naming rule gives it, which no
registry has: should it be started after all, that fails with the name of what is missing, instead of pulling from upstream.
"""

import base64
import binascii
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))   # python -I leaves the script's directory out
import mirror_images as mirror  # noqa: E402

# argument -> the image's name. cert-manager starts its ACME solver for an HTTP-01 challenge only; the issuers here are self-signed and its
# one way out is the API server (deploy/kubernetes/ha-postgres/platform.yaml, held by tools/ha_check.py)
UNUSED = {"--acme-http01-solver-image": "cert-manager-acmesolver"}
IS_IMAGE = re.compile(r"image(?:[_-]?name)?$", re.I)
QUALIFIED = re.compile(r"(?<![\w./:@-])(?:[a-z0-9-]+(?:\.[a-z0-9-]+)+(?::\d+)?|localhost(?::\d+)?)/[a-z0-9._/-]*[a-z0-9](?::\w[\w.-]*)?(?:@sha256:[0-9a-f]+)?")
Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
Dumper = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


class Rewriter:
    def __init__(self) -> None:
        entries = mirror.load_list()
        self.index, self.targets = mirror.index_entries(entries), mirror.target_index(entries)
        self.done: dict[str, str] = {}
        self.unused: dict[str, str] = {}
        self.refused: dict[str, str] = {}

    def image(self, text: str, argument: str = "") -> str:
        """The mirror's name of one reference; refused (and returned as it is) when there is none."""
        ref = mirror.parse_ref(text)
        if ref is None:
            self.refused[text] = "not a literal image reference"
            return text
        if ref.repo == mirror.TARGET_REPO:
            entry = self.targets.get(f"{ref.repo}:{ref.tag}")
            why = "not in the list" if entry is None else "pinned to another digest than the listed one" if ref.digest and ref.digest != entry.ref.digest else ""
            new = text
        else:
            entry, why = mirror.match(ref, self.index)
            new = mirror.mirror_text(ref, entry) if entry else text
        if entry is None and argument in UNUSED:
            encoded = ref.tag if ref.repo == mirror.TARGET_REPO else mirror.encode_tag(ref)
            if f"__{UNUSED[argument]}__" in encoded:
                self.unused[text] = f"{mirror.TARGET_REPO}:{encoded}"
                return self.unused[text]
        if why:
            self.refused[text] = why
            return text
        self.done[text] = new
        return new

    def string(self, text: str, name: str = "") -> str:
        """One string; `name` is what it is called (a key, a variable, an argument)."""
        if IS_IMAGE.search(name):
            return self.image(text, name) if text.strip() else text

        def one(m: re.Match) -> str:
            ref = m[0]
            host = ref.split("/", 1)[0]
            # without a tag or a digest only a registry's name tells an image from an API group or an annotation (cert-manager.io/...)
            return self.image(ref) if host in mirror.KNOWN_HOSTS or "@" in ref or ":" in ref.rsplit("/", 1)[-1] else ref
        return QUALIFIED.sub(one, text)

    def arguments(self, items: list) -> list:
        out, before = [], ""
        for x in items:
            if not isinstance(x, str):
                out.append(self.walk(x))
                before = ""
                continue
            flag, eq, value = x.partition("=")
            if x.startswith("-") and eq:
                out.append(f"{flag}={self.string(value, flag)}")
            else:
                out.append(self.string(x, before if not x.startswith("-") else ""))
            before = x if x.startswith("-") and not eq else ""
        return out

    def secret(self, data: dict) -> dict:
        out = {}
        for k, v in data.items():
            out[k] = v
            try:
                text = base64.b64decode(v).decode()
            except (binascii.Error, UnicodeDecodeError, TypeError, ValueError):
                continue   # not text: a key, a certificate in DER
            new = self.string(text.strip(), k)
            if new != text.strip():
                out[k] = base64.b64encode(text.replace(text.strip(), new).encode()).decode()
        return out

    def walk(self, node, name: str = "", crd: bool = False):
        if isinstance(node, str):
            return node if crd and name == "description" else self.string(node, name)
        if isinstance(node, list):
            return self.arguments(node) if name in ("args", "command") else [self.walk(x, name, crd) for x in node]
        if not isinstance(node, dict):
            return node
        if isinstance(node.get("name"), str) and isinstance(node.get("value"), str):   # an environment variable
            return {k: self.string(v, node["name"]) if k == "value" else v if k == "name" else self.walk(v, k, crd) for k, v in node.items()}
        return {k: self.walk(v, str(k), crd) for k, v in node.items()}

    def document(self, doc):
        if not isinstance(doc, dict):
            return doc
        if doc.get("kind") == "Secret" and isinstance(doc.get("data"), dict):
            rest = {k: v if k == "data" else self.walk(v, k) for k, v in doc.items()}
            return {**rest, "data": self.secret(doc["data"])}
        return self.walk(doc, crd=doc.get("kind") == "CustomResourceDefinition")


def main() -> int:
    if len(sys.argv) > 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        docs = [d for d in yaml.load_all(sys.stdin, Loader=Loader) if d]
    except yaml.YAMLError as e:
        print(f"FAIL: the manifest is not YAML: {e}", file=sys.stderr)
        return 1
    if not docs:
        print("FAIL: the manifest is empty", file=sys.stderr)
        return 1
    rewriter = Rewriter()
    out = [rewriter.document(d) for d in docs]
    for text, why in rewriter.refused.items():
        print(f"FAIL: the manifest names the image {text}: {why} (releases/mirror-images.yaml)", file=sys.stderr)
    if rewriter.refused:
        return 1
    for text, new in rewriter.done.items():
        if new != text:
            print(f"{text} -> {new}", file=sys.stderr)
    for text, new in rewriter.unused.items():
        print(f"NOT MIRRORED, never run here: {text} -> {new}", file=sys.stderr)
    yaml.dump_all(out, sys.stdout, Dumper=Dumper, sort_keys=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())

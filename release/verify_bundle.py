"""Verify exact file identities and the source Git tree of a civilian release."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath


def safe_name(value):
    if not isinstance(value, str):
        raise ValueError("Bundle path must be a string")
    rel = PurePosixPath(value)
    if (not value or value in {".", "BUNDLE-MANIFEST.json"} or rel.is_absolute()
            or ".." in rel.parts or "\\" in value or rel.as_posix() != value):
        raise ValueError("Unsafe or noncanonical bundle path")
    return rel


def object_sha(kind, content):
    header = kind.encode() + b" " + str(len(content)).encode() + b"\0"
    return hashlib.sha1(header + content).digest()


def source_tree(root, names):
    tree = {}
    for name in names:
        rel = safe_name(name)
        node = tree
        for part in rel.parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise ValueError("Source file/directory collision")
        if rel.parts[-1] in node:
            raise ValueError("Duplicate source path")
        node[rel.parts[-1]] = object_sha("blob", root.joinpath(*rel.parts).read_bytes())
    def encode(node):
        entries = []
        for name, value in node.items():
            directory = isinstance(value, dict)
            key = (name + ("/" if directory else "")).encode("utf-8")
            mode = b"40000" if directory else b"100644"
            digest = encode(value) if directory else value
            entries.append((key, mode + b" " + name.encode("utf-8") + b"\0" + digest))
        return object_sha("tree", b"".join(data for _, data in sorted(entries)))
    return encode(tree).hex()


def verify(root):
    root = Path(root).resolve()
    manifest = json.loads((root / "BUNDLE-MANIFEST.json").read_text())
    if manifest.get("schema") != "tengwaross-civilian-bundle-v1":
        raise ValueError("Unknown bundle manifest")
    expected = {"BUNDLE-MANIFEST.json"}
    entries = manifest["files"]
    if not isinstance(entries, list):
        raise ValueError("Expected a bundle member list")
    for entry in entries:
        rel = safe_name(entry["path"])
        if entry["path"] in expected:
            raise ValueError("Duplicate bundle path")
        path = root.joinpath(*rel.parts)
        if path.is_symlink() or root not in path.resolve().parents:
            raise ValueError("Bundle member leaves its directory")
        data = path.read_bytes()
        if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise ValueError("File identity mismatch: " + entry["path"])
        expected.add(entry["path"])
    descendants = list(root.rglob("*"))
    if any(p.is_symlink() for p in descendants):
        raise ValueError("Bundle contains a symlink")
    found = {p.relative_to(root).as_posix() for p in descendants if p.is_file()}
    if found != expected:
        raise ValueError("Bundle file set differs from its manifest")
    sources = manifest.get("source_files")
    if not isinstance(sources, list) or not sources or len(set(sources)) != len(sources):
        raise ValueError("Expected a unique source file list")
    if not set(sources) <= expected - {"BUNDLE-MANIFEST.json"}:
        raise ValueError("Source list contains an unverified member")
    tree = source_tree(root, sources)
    if tree != manifest["public_source_tree"]:
        raise ValueError("Public source tree identity mismatch")
    return {"status": "verified", "files": len(entries),
            "version": manifest["version"], "public_source_tree": tree,
            "source_tree_verified": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory")
    print(json.dumps(verify(parser.parse_args().directory), indent=2))

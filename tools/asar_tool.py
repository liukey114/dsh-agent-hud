"""Minimal read-only Electron .asar inspector/extractor for local DSH docs/assets."""
import json
import os
import struct
import sys


class Asar:
    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        head = self.f.read(16)
        self.header_size = struct.unpack("<I", head[4:8])[0]
        self.json_size = struct.unpack("<I", head[12:16])[0]
        self.header = json.loads(self.f.read(self.json_size).decode("utf-8"))
        self.base = 8 + self.header_size

    def walk(self, node=None, prefix=""):
        node = node or self.header
        for name, child in node.get("files", {}).items():
            rel = prefix + name
            if "files" in child:
                yield from self.walk(child, rel + "/")
            else:
                yield rel, child

    def read(self, rel):
        node = self.header
        for part in rel.split("/"):
            node = node["files"][part]
        if "link" in node:
            return self.read(node["link"])
        self.f.seek(self.base + int(node["offset"]))
        return self.f.read(node["size"])

    def extract(self, rel, out_root):
        out = os.path.join(out_root, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        data = self.read(rel)
        with open(out, "wb") as w:
            w.write(data)
        return out


if __name__ == "__main__":
    asar_path = sys.argv[1]
    cmd = sys.argv[2]
    a = Asar(asar_path)
    if cmd == "list":
        needle = sys.argv[3] if len(sys.argv) > 3 else ""
        for rel, node in a.walk():
            if needle in rel and "link" not in node:
                print(node["size"], rel)
    elif cmd == "extract":
        prefix, out_root = sys.argv[3], sys.argv[4]
        n = 0
        for rel, node in a.walk():
            if rel.startswith(prefix) and "link" not in node:
                a.extract(rel, out_root)
                n += 1
        print("extracted", n, "files")
    elif cmd == "cat":
        sys.stdout.buffer.write(a.read(sys.argv[3]))

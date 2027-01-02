"""Write a Lua file as a C string, so that the DLL carries it.

Usage: embed_lua.py NAME source.lua target.h
"""
import json
import sys

name, source, target = sys.argv[1:]
with open(source, encoding="ascii") as lua:
    lines = [json.dumps(line) for line in lua]
with open(target, "w", encoding="ascii") as header:
    header.write(f"/* made from {source} by embed_lua.py */\n")
    header.write(f"static const char {name}[] =\n    ")
    header.write("\n    ".join(lines) + ";\n")

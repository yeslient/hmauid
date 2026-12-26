#!/usr/bin/env python3
"""Read-only JSON type checks using JSON Pointer paths. No schema or device access."""
import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import re
import sys


MAX_DEPTH = 256
MAX_BYTES = 8 * 1024 * 1024
TYPES = {dict: "object", list: "array", str: "string", int: "number",
         bool: "boolean", type(None): "null"}


def number(_):
    # Only the type matters. Don't retain digits or convert unbounded numbers.
    return 0


def check_depth(text):
    # Native JSON decoders have different recursion limits. Bound containers
    # before decoding and leave syntax and escape validation to json.loads.
    # Every level needs an opener. Counting even quoted ones is a safe upper
    # bound, and str.count avoids a Python loop over large strings and arrays.
    if text.count('[') + text.count('{') <= MAX_DEPTH:
        return
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise ValueError(f"nesting exceeds {MAX_DEPTH} levels")
        elif char in "]}":
            depth -= 1


def reject_constant(_):
    raise ValueError("NaN and Infinity are not JSON numbers")


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate object key")
        result[key] = value
    return result


def parse_rule(rule):
    pointer, separator, expected = rule.rpartition("=")
    if not separator or expected not in TYPES.values():
        raise argparse.ArgumentTypeError("expected POINTER=TYPE")
    if (pointer and not pointer.startswith("/")) or re.search(r"~(?![01])", pointer):
        raise argparse.ArgumentTypeError("invalid JSON Pointer (escape ~ as ~0 and / as ~1)")
    tokens = [part.replace("~1", "/").replace("~0", "~")
              for part in pointer.split("/")[1:]]
    return pointer, tokens, expected


def field_error(value, tokens, expected, required):
    missing = "missing required field" if required else None
    for token in tokens:
        if isinstance(value, dict):
            if token not in value:
                return missing
            value = value[token]
        elif isinstance(value, list):
            if not re.fullmatch(r"0|[1-9][0-9]*", token):
                return "invalid array index"
            # Bound conversion even if the pointer has thousands of digits.
            if len(token) > len(str(len(value))):
                return missing
            index = int(token)
            if index >= len(value):
                return missing
            value = value[index]
        else:
            return f"expected object or array, got {TYPES[type(value)]}"
    actual = TYPES[type(value)]
    if actual != expected:
        return f"expected {expected}, got {actual}"
    return None


def location(pointer):
    label = json.dumps(pointer) if pointer else "<root>"
    return label if len(label) <= 180 else label[:120] + "..." + label[-57:]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=f"Read-only UTF-8 JSON checks (max {MAX_BYTES} bytes, {MAX_DEPTH} levels).",
        epilog="Types: object, array, string, number, boolean, null. "
               "Use =object for the root or /items/0/name=string for a field. "
               "Repeated paths must agree on type; required takes precedence. "
               "Exit: 0 valid, 1 invalid document or field, 2 usage or input error.",
        allow_abbrev=False)
    parser.add_argument("file", help="path to JSON file, or - for standard input")
    for option in ("required", "optional"):
        parser.add_argument(f"--{option}", action="append", type=parse_rule, default=[],
                            metavar="POINTER=TYPE", help="must exist and match" if option == "required"
                            else "may be absent but must match if present")
    args = parser.parse_args(argv)
    rules = {}
    for required, group in ((True, args.required), (False, args.optional)):
        for pointer, tokens, expected in group:
            # Required rules come first; never weaken one with a later optional rule.
            _, first_type, _ = rules.setdefault(pointer, (tokens, expected, required))
            if first_type != expected:
                parser.error(f"conflicting types for {location(pointer)}")
    try:
        source = nullcontext(sys.stdin.buffer) if args.file == "-" else Path(args.file).open("rb")
        with source as stream:
            data = bytearray()
            while chunk := stream.read(min(65536, MAX_BYTES + 1 - len(data))):
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    print(f"Input exceeds {MAX_BYTES} bytes", file=sys.stderr)
                    return 1
    except OSError as error:
        print(f"Cannot read input: {error.strerror}", file=sys.stderr)
        return 2

    try:
        text = data.decode("utf-8-sig")
        del data
        check_depth(text)
        document = json.loads(text, parse_constant=reject_constant,
                              object_pairs_hook=unique_object, parse_int=number, parse_float=number)
    except UnicodeDecodeError:
        print("Invalid UTF-8 input", file=sys.stderr)
        return 1
    except json.JSONDecodeError as error:
        print(f"Invalid JSON at line {error.lineno}, column {error.colno}", file=sys.stderr)
        return 1
    except RecursionError:
        print("JSON nesting too deep", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Invalid JSON: {error}", file=sys.stderr)
        return 1

    failed = False
    for pointer, (tokens, expected, required) in rules.items():
        issue = field_error(document, tokens, expected, required)
        if issue:
            print(f"{location(pointer)}: {issue}", file=sys.stderr)
            failed = True
    if failed:
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

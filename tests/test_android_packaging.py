import fnmatch
import os
import re
import unittest


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Chaquopy 16 (AndroidPlatform.loadNativeLibs) loads these on every Python.start(); the engine
# cannot start when one of them is left out of the APK.
REQUIRED_NATIVE_LIBS = [
    "lib/%s/lib%s_%s.so" % (abi, name, suffix)
    for abi in ("arm64-v8a", "x86_64")
    for name in ("crypto", "ssl", "sqlite3")
    for suffix in ("chaquopy", "python")
] + ["lib/%s/libpython3.11.so" % abi for abi in ("arm64-v8a", "x86_64")] + \
    ["lib/%s/libchaquopy_java.so" % abi for abi in ("arm64-v8a", "x86_64")]


def gradle_text():
    with open(os.path.join(PROJECT_ROOT, "android", "app", "build.gradle.kts"), encoding="utf-8") as handle:
        return handle.read()


def packaging_excludes(text):
    """Every pattern given to an ``excludes +=`` / ``exclude(...)`` in the packaging block."""
    code = "\n".join(line.split("//", 1)[0] for line in text.splitlines())
    start = code.find("packaging {")
    if start < 0:
        return []
    depth, end = 0, len(code)
    for index in range(start, len(code)):
        if code[index] == "{":
            depth += 1
        elif code[index] == "}":
            depth -= 1
            if depth == 0:
                end = index
                break
    block = code[start:end]
    patterns = []
    for match in re.finditer(r"excludes\s*(?:\+=|=|\.add|\.addAll)\s*\(?\s*(?:listOf|setOf)?\(?([^)\n]*)", block):
        patterns += re.findall(r'"([^"]+)"', match.group(1))
    for match in re.finditer(r"exclude\(\s*\"([^\"]+)\"", block):
        patterns.append(match.group(1))
    return patterns


class AndroidPackagingTests(unittest.TestCase):
    def test_the_parser_sees_an_exclude(self):
        sample = 'packaging {\n jniLibs {\n  excludes += listOf("**/libsqlite3_python.so")\n }\n}\n'
        self.assertEqual(packaging_excludes(sample), ["**/libsqlite3_python.so"])

    def test_no_native_library_python_needs_to_start_is_excluded(self):
        patterns = packaging_excludes(gradle_text())
        for pattern in patterns:
            for lib in REQUIRED_NATIVE_LIBS:
                for candidate in (lib, "/" + lib):
                    self.assertFalse(fnmatch.fnmatch(candidate, pattern),
                                     "%r leaves out %s, which Python.start() loads" % (pattern, lib))


if __name__ == "__main__":
    unittest.main()

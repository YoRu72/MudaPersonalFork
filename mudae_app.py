"""MudaFork.exe entry: the 6.1 interface window (mudae_core.pc_host).

``--classic`` opens the classic editor; ``--preset`` / ``--all`` keep running
profiles headless exactly as before (mudae_preset_editor).
"""

import sys

CLASSIC_FLAGS = ("--preset", "--all", "--stagger-index")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--classic" in argv or any(a.split("=")[0] in CLASSIC_FLAGS for a in argv):
        import mudae_preset_editor
        sys.argv = [sys.argv[0]] + [a for a in argv if a != "--classic"]
        return mudae_preset_editor.main()
    from mudae_core import pc_host
    return pc_host.main(argv)


if __name__ == "__main__":
    sys.exit(main())

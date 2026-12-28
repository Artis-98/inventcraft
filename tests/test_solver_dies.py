"""The solver's process gone without an answer (GitHub #179): what is said
is what happened, not a guess at the memory.

The mesher is built for processors with AVX2. On an older one the system
ends the solver at its first such instruction, at any fineness.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402

harness.needs_mesher()

from inventcraft.simulation import study as st  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)))
    if not cond:
        FAILS.append(name)


def said(code):
    """What a study says when its solver is this program instead."""
    st._command = lambda folder: [sys.executable, "-c", code]
    job = st.Job.__new__(st.Job)
    job.folder, job.data = tempfile.mkdtemp(prefix="ic_dies_"), {}
    try:
        st.solve(job, st.Study(refine=0))
    except st.StudyError as exc:
        return str(exc)
    return "no error"


def ends(windows, signal):
    """A program that ends as the system ends one."""
    return ("import ctypes; ctypes.windll.kernel32.ExitProcess(%d)" % windows
            if sys.platform == "win32" else
            "import os; os.kill(os.getpid(), %d)" % signal)


told = said(ends(0xC000001D, 4))
check("an instruction the processor does not have: it says AVX2",
      "AVX2" in told and "memory" not in told, told)
told = said("import sys; print('libTKernel.so: cannot open', file=sys.stderr);"
            " sys.exit(3)")
check("its last words are passed on", "libTKernel.so: cannot open" in told
      and "memory" not in told, told)
told = said("import sys; sys.stderr.write('x' * 3000000); sys.exit(3)")
check("much said does not block it, nor fill the window",
      "stopped without an answer" in told and len(told) < 400, len(told))
told = said(ends(0xC0000017, 9))
check("ended for want of memory: it says so", "memory" in told
      and "AVX2" not in told, told)

print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
